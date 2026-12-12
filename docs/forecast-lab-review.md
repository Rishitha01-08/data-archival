# Forecast lab review

Open Forecast lab in Archival Lab. Visitors can inspect the initial model preview. Sign in to advance the replay, save progress, and demonstrate that a refresh restores the same position. The synthetic feed starts with 28 observed days for five objects. Each advance stores one additional date of observed reads, updates the forecast cutoff and rebuilds the decision report. SQLite stores replay batches separately for each account. The synthetic model and test metrics are bundled, so viewing the demo requires neither a training run nor AWS credentials.

## Guide walkthrough

1. Open Forecast lab. Explain the two date ranges. The model observes the preceding 28 days and predicts the chance of any read in the following 28 days.
2. Select exports/analytics and note the weekly reads, probability, and proposed action. Sign in, choose **Ingest next day** twice, and inspect how the new reads appear in the latest week. Refresh and verify the dates persist.
3. Select finance/hold and app/interactive. Highlight the hold and retrieval-delay rules. Select legacy/untracked to show why incomplete coverage leaves the probability unknown.
4. Compare average precision and Brier score for logistic regression and the historical-frequency baseline in the held-out results. These results are from a chronological synthetic experiment.
5. Open Compare policies to discuss the trade-off between storage savings and restore delays. Cost and policy rules drive the review queue. The forecast supplies evidence to the reviewer and never moves an object.

The public faculty demo uses free PythonAnywhere hosting and needs regular expiry checks. Its free web apps have a one-month expiry and one web worker. Check the Web tab and extend before each review through May 2027. Keep the local run available as a fallback. Avoid production customer data on the demo host until the company approves the environment. [PythonAnywhere free account features](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/)

## Local fallback

Run from the repository folder in PowerShell.

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8765
```

Open http://127.0.0.1:8765/#forecast. The simulated ingestion runs only when you press the button. Live AWS logging and the Windows collector are separate from this demo.

## Company pilot

Validate ingestion and forecast calibration on a company's approved, anonymized workload first. Verify stable object identity, coverage reconciliation, and policy metadata. Compare realized storage savings, restore charges, SLA misses, and inference latency against the baselines before using the results to approve any Lifecycle changes. The [AWS pilot guide](aws-operational-pilot.md) describes the optional read-only connection.
