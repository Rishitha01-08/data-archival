# S3 archival recommendation prototype

Run from the repository folder in PowerShell with Python 3.10 or later. The prototype uses the Python standard library and operates on local CSV files.

```powershell
python .\recommend.py --catalog .\catalog.csv --access-log .\access-log.csv --as-of 2026-12-01 --output .\output\recommendations.csv
```

The command creates `output\recommendations.csv` and prints its absolute path. The CSV includes each object's current and recommended tiers, the observed read count, retrieval limits and modeled delays, estimated monthly costs and savings in USD, and a recommendation reason.

Run the tests with:

```powershell
python -m unittest -v
```

## Inputs and assumptions

- `catalog.csv` contains one row per object. Use `true` or `false` for `on_hold` and a whole number of minutes for `max_retrieval_minutes`.
- `access-log.csv` contains one row per full-object read with an ISO date. The 30-day window includes its start date and excludes `--as-of`. The demo counts November 1 through 30, 2026.
- A hold keeps the current tier. For other objects, the prototype considers the current tier and colder tiers within the retrieval limit, then picks the lowest estimated cost. Ties favor the warmer tier. If the current tier already exceeds the delay limit, the report flags it for manual review.

| Modeled S3 tier | Retrieval delay (minutes) | Storage (USD/GB-month) | Retrieval (USD/GB) |
| --- | ---: | ---: | ---: |
| Standard | 0 | 0.023 | 0 |
| Glacier Flexible Retrieval | 300 | 0.0036 | 0.01 |
| Glacier Deep Archive | 720 | 0.00099 | 0.02 |

The table uses synthetic rates and delays for the demo. Monthly estimates add one month of storage and the cost of repeating the observed reads. They omit transition and request fees, minimum storage durations, restored copies, and data transfer. For example, storing the 100 GB backup in Flexible Retrieval costs $0.36 and retrieving it once costs $1.00, for a modeled total of $1.36 per month.

## Historical trace import

Clone the authors' reference repository next to this checkout as `motta-reference`.
See [the dataset audit](docs/data-audit.md) for the source revision and limitations.

```powershell
.\.venv\Scripts\python.exe .\import_motta.py --data-dir ..\motta-reference\data --output .\output\motta-weekly.csv
.\.venv\Scripts\python.exe -m unittest -v
```

Omit `--output` to validate the source and print counts without writing a CSV.

## Namespace forecast validation

From the repository folder in PowerShell, use Python 3.12 to set up the environment. If `.venv` already uses Python 3.12, skip the first line.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements-forecast.txt
```

After importing the historical trace as described above, run the test suite and validation experiment.

```powershell
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe .\forecast.py --input .\output\motta-weekly.csv
```

The [experiment protocol](docs/experiment-protocol.md) defines the chronological splits and model selection rules. `output\forecast-validation.json` contains the validation positive rate, baseline metrics, and metrics for each logistic regression candidate, including the selected `C` for each population. `output\forecast-models.joblib` stores the two selected training-fitted pipelines, keyed by population, with their log transform, scaler, and classifier.

## Frozen final-test forecast

From the repository folder in PowerShell, use the same environment and imported trace. Run the tests before scoring the reserved rows.

```powershell
.\.venv\Scripts\python.exe -m unittest -v
if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\python.exe .\forecast.py --input .\output\motta-weekly.csv --final-test }
```

The final-test command fits the original training rows with fixed `C=10` for Pop1 and `C=0.01` for Pop2. It writes metrics, verified row counts, and run details to `output\forecast-final-test.json`.

## Import a provider-independent external dataset

The [version 1 CSV templates and coverage rules](docs/external-data-import.md) describe the object inventory and access-event formats. Run the sample import from the repository folder in PowerShell. The importer uses the Python standard library.

```powershell
.\.venv\Scripts\python.exe .\import_external.py --inventory .\templates\external\object-inventory-v1.csv --events .\templates\external\access-events-v1.csv --window-start 2026-11-01T00:00:00Z --window-end 2026-12-01T00:00:00Z --output-dir .\output\external
```

On success, the command writes `output\external\dataset.json` and `output\external\validation-report.json`. The sample includes a verified zero-read object and objects with incomplete or unknown coverage.

### Recommend storage classes

Import the recommendation example, then join the normalized dataset to its [version 1 storage policy](docs/external-data-import.md#storage-policy-and-recommendations). Run these commands from the repository folder in PowerShell.

```powershell
.\.venv\Scripts\python.exe .\import_external.py --inventory .\examples\external-recommendation\inventory.csv --events .\examples\external-recommendation\access-events.csv --window-start 2026-11-01T00:00:00Z --window-end 2026-12-01T00:00:00Z --output-dir .\output\external-demo
if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\python.exe .\recommend_external.py --dataset .\output\external-demo\dataset.json --policy .\examples\external-recommendation\storage-policy.csv --restore-workload .\examples\external-recommendation\restore-workload.csv --prices .\pricing\aws-s3-us-east-1.json --output .\output\external-demo\recommendations.json }
```

The report is written to `output\external-demo\recommendations.json`. See the [us-east-1 rate audit and restore workload format](docs/aws-s3-benchmark-rates.md) for the benchmark inputs.

## Replay S3 archive policies

Run the hand-checkable workload and the seeded workload from the repository folder in PowerShell.

```powershell
.\.venv\Scripts\python.exe .\replay_s3.py --prices .\pricing\aws-s3-us-east-1.json --seed 42 --output-dir .\output\policy-replay
```

The command writes `summary.csv`, `events.json`, `workloads.json`, and `violations.csv` under `output\policy-replay`. The [replay protocol](docs/s3-policy-replay.md) defines the four methods, chronological ordering, terminal commitments, and audit counters.

### Run the multi-seed S3 benchmark

From the repository folder in PowerShell, run the [three predeclared scenarios](docs/s3-multiseed-benchmark.md) with seeds 42–46 and the checked-in regional price snapshot.

```powershell
.\.venv\Scripts\python.exe .\benchmark_s3_replay.py --output-dir .\output\policy-benchmark
```

- `output\policy-benchmark\per_run.csv` contains all 60 policy results and their matched cost differences.
- `output\policy-benchmark\summary.csv` contains scenario and pooled medians, ranges, cheapest counts, and operational metrics.
- `output\policy-benchmark\cost_aware_losses.csv` lists runs where cost-aware exceeded the cheapest policy.
- `output\policy-benchmark\manifest.json` records the run settings, price snapshot, and workload fingerprints.

## Run the local website

From the repository folder in PowerShell, generate the synthetic comparison data and start the server. Python 3.12 and its standard library are sufficient. If needed, create the environment with `py -3.12 -m venv .venv`. Skip the benchmark command when the summary already exists.

```powershell
.\.venv\Scripts\python.exe .\benchmark_s3_replay.py --output-dir .\output\policy-benchmark
.\.venv\Scripts\python.exe .\web_app.py --port 8765
```

Open [Archival Lab](http://127.0.0.1:8765/) and keep the PowerShell window open. Use **New analysis** to try the sample or upload the [version 1 inventory, access events, and storage policy CSVs](docs/external-data-import.md) with an analysis window. Supply the [optional restore workload CSV](templates/external/s3-restore-workload-v1.csv) to price archive candidates. **Recommendations** includes object filters, cost and coverage details, and a CSV export of the analysis. **Compare policies** reads the actual synthetic benchmark summary. The server binds to loopback, needs no AWS credentials, and handles each upload in memory. The current analysis is cleared when the page reloads.

### Run the database-backed website on Windows

The full app adds accounts and private saved analyses. It uses SQLite locally and PostgreSQL on Render. The bundled sample and synthetic comparison are public. Uploads require sign-in, and only derived reports are saved to history.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements-web.txt
.\.venv\Scripts\python.exe .\benchmark_s3_replay.py
.\.venv\Scripts\python.exe .\manage.py migrate
.\.venv\Scripts\python.exe .\manage.py runserver 127.0.0.1:8765
```

Open [Archival Lab](http://127.0.0.1:8765/). Stop the lightweight server above first if it is already running on this port. Run database and account tests with `.\.venv\Scripts\python.exe .\manage.py test capstone`.

### Public deployment

[The Render Blueprint](render.yaml) prepares a Python web service and managed PostgreSQL in the same region. It configures Gunicorn, a database health check, an autogenerated secret, a private database connection, and automatic migrations before startup. The build regenerates the synthetic benchmark. Service and database plans in the Blueprint are paid resources, so review the plan selections in Render before provisioning.

Connect the Git repository containing the deployment files in **Render Dashboard → New → Blueprint**. After provisioning, use the generated HTTPS URL to check `/healthz`, open the sample, sign in, upload a sample dataset, and reopen its saved report after a refresh. Check that a second account cannot see or open that report. No AWS account is involved. [Render Blueprint reference](https://render.com/docs/blueprint-spec) · [Render web services](https://render.com/docs/web-services)

### Free review and conference demo

See [PythonAnywhere deployment](docs/pythonanywhere.md) for the free Django and
SQLite setup. The public sample and synthetic comparison can be demonstrated
without connecting an AWS account.

## Faculty review

See the [faculty demo walkthrough](docs/faculty-demo.md) for the public URL,
example upload files, and explanation of the forecasting and cost results.
