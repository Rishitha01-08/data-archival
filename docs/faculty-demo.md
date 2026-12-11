# Faculty demo

[Open Archival Lab](https://0108rishi.pythonanywhere.com/#new). The [health check](https://0108rishi.pythonanywhere.com/healthz) should return `{"status":"ok"}`. The [benchmark API](https://0108rishi.pythonanywhere.com/api/benchmark) returns JSON. Use the website for the main presentation.

## Five-minute walkthrough

1. Explain the problem. Cold storage can lower storage charges, but retrieval requests, restores and waiting time can make it a poor fit for some objects.
2. Click **New analysis > Try sample**. Select `archive` to show the cost breakdown. Select `held` and `low-delay` to explain the policy checks. Select `unknown` to show what the system does when access-log coverage is missing.
3. Sign in with a demo account. In **New analysis**, upload the four files from [the example folder](../examples/external-recommendation) and enter the exact UTC window below. Click **Run analysis**, inspect the results, and reopen the report in **Saved analyses**. You can export the result as a CSV.
4. Open **Compare policies**. Switch from **Cold-heavy** to **Bursty** to show why a policy can save money in one workload and cost more in another.
5. Explain the evidence. The namespace model improved held-out predictive scores. The object-level cost comparison is a synthetic replay under the documented AWS pricing and restore assumptions.

| Upload field | Example file |
| --- | --- |
| Object inventory | `inventory.csv` |
| Access events | `access-events.csv` |
| Storage policy | `storage-policy.csv` |
| Restore workload | `restore-workload.csv` |

Use the start `2026-11-01T00:00:00Z` and the exclusive end `2026-12-01T00:00:00Z`.

## Data and results

- The four website inputs are synthetic object-level examples. The restore scenario specifies one full-object restore and two days of temporary copy storage.
- The forecasting experiment uses Pop1 and Pop2 weekly namespace counts from the base paper's repository. It forecasts access over the next four weeks. Held-out average precision rose from 0.6404 to 0.6647 for Pop1 and from 0.6409 to 0.6682 for Pop2. See [the dataset audit](data-audit.md) and [forecasting protocol](experiment-protocol.md).
- The policy comparison replays three synthetic object workloads over five seeds. Estimated costs include outstanding commitments. Cost-aware and fixed age tied across the five cold-heavy runs. Always Standard won all five bursty runs. See [the benchmark protocol](s3-multiseed-benchmark.md).
- For a later live-data experiment, export object metadata and scoped S3 read logs from a sandbox. Convert them to the [external CSV format](external-data-import.md) and supply policy limits and verified coverage. The demo uses a dated us-east-1 pricing snapshot in recommendation mode.

Before each review, check the PythonAnywhere expiry date and use the free extension before expiry. Test the sample and sign-in, and keep the local demo available.
