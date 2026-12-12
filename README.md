# Archival Lab

Archival Lab helps a storage administrator review which objects should stay in
their current storage class and which could move to a lower-cost tier. Upload
object metadata, read events and policy limits, then inspect the recommendation,
its estimated cost and any blocked transitions.

[Live demo](https://0108rishi.pythonanywhere.com/#new) |
[Faculty walkthrough](docs/faculty-demo.md) |
[Health check](https://0108rishi.pythonanywhere.com/healthz) |
[Benchmark API](https://0108rishi.pythonanywhere.com/api/benchmark)

## Try it

1. Open **New analysis** and click **Try sample**. Inspect the move, hold,
   retrieval-limit and missing-coverage cases.
2. Open **Compare policies** and switch between Cold-heavy, Bursty and Mixed.
3. To try an upload, sign in and select the four [example files](examples/external-recommendation).
   Match them to **Object inventory**, **Access events**, **Storage policy** and
   **Restore workload**. Set the start to `2026-11-01T00:00:00Z` and the exclusive
   end to `2026-12-01T00:00:00Z`. Run the analysis, export its CSV or reopen the
   report under **Saved analyses**.

The examples are synthetic. Treat estimated costs and modeled waits as
decision-support inputs. The app recommends actions and requires no cloud keys.
The public demo processes encoded requests up to 16 MiB synchronously.

## Cloud support

| Provider | What the app can estimate | Required input |
| --- | --- | --- |
| AWS S3 | Standard and Glacier Flexible Retrieval in the audited scope. Deep Archive is excluded from ranking where price components are unresolved. | Bundled `us-east-1` snapshot and object-level inputs |
| Google Cloud Storage | Online-tier cost comparison | Your regional [pricing profile](docs/online-cloud-profiles.md) |
| Microsoft Azure Blob Storage | Online-tier cost comparison | Your regional, account and redundancy-specific profile |
| IBM Cloud Object Storage | Online-tier cost comparison for declared supported transitions | Your location and service-plan profile |
| Other providers | Online tiers that fit the profile contract | Your source-linked prices and transition rules |

A custom profile supplies prices, tier rules and billing units. The app does
not verify them against your cloud account. The published policy replay uses
AWS pricing. [Provider profile instructions](docs/online-cloud-profiles.md)

## Run locally on Windows

Use Python 3.12. In PowerShell, clone this repository or change into your
existing checkout. Skip `venv` creation if your environment already exists.

```powershell
git clone https://github.com/Rishitha01-08/data-archival.git
Set-Location data-archival
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements-web.txt
.\.venv\Scripts\python.exe .\benchmark_s3_replay.py
.\.venv\Scripts\python.exe .\manage.py migrate
.\.venv\Scripts\python.exe .\manage.py runserver 127.0.0.1:8765
```

Open [the local site](http://127.0.0.1:8765/). The browser UI does not require
Node.js. The local Django app uses SQLite and supports private saved analyses.
For a quick in-memory preview, run `web_app.py --port 8765` instead.

## Repository map

| Start here | Purpose |
| --- | --- |
| `capstone/`, `manage.py`, `web/` | Django routes, account and history storage, and the browser interface |
| `import_external.py`, `recommend_external.py` | CSV validation, normalization and recommendation workflow |
| `aws_s3_adapter.py`, `online_tier_adapter.py`, `pricing/` | Regional costs, provider-profile validation and transition checks |
| `import_motta.py`, `forecast.py` | Historical namespace trace import and forecasting experiments |
| `replay_s3.py`, `replay_workloads.py`, `benchmark_s3_replay.py` | Audited AWS policy replay and multi-seed comparison |
| `templates/`, `examples/`, `fixtures/`, `docs/` | Input schemas, demo and test data, deployment and research documentation |

The flat Python entry points are intentional so the scripts in the README run
directly from the repository root. Generated reports and local databases are
written under the ignored `output/` folder.

## Reproduce the research

### Namespace forecasting

Download the [authors' reference repository](https://github.com/FlavioAAMotta/multi-class)
beside this checkout as `motta-reference`. Use the source revision recorded in
the [data audit](docs/data-audit.md).

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\requirements-forecast.txt
.\.venv\Scripts\python.exe .\import_motta.py --data-dir ..\motta-reference\data --output .\output\motta-weekly.csv
.\.venv\Scripts\python.exe .\forecast.py --input .\output\motta-weekly.csv
.\.venv\Scripts\python.exe .\forecast.py --input .\output\motta-weekly.csv --final-test
```

Pop1 and Pop2 measure weekly namespace activity. Held-out average precision
improved from 0.6404 to 0.6647 on Pop1 and from 0.6409 to 0.6682 on Pop2.
The labels, splits and metrics are defined in the [experiment protocol](docs/experiment-protocol.md).

### Object-level policy replay

```powershell
.\.venv\Scripts\python.exe .\replay_s3.py --prices .\pricing\aws-s3-us-east-1.json --seed 42 --output-dir .\output\policy-replay
.\.venv\Scripts\python.exe .\benchmark_s3_replay.py --output-dir .\output\policy-benchmark
```

The benchmark compares four policies on three synthetic scenarios and five
seeds. Cost-aware tied fixed age on the cold-heavy runs, while always-Standard
won all bursty runs. The generated CSVs and manifest are in
`output/policy-benchmark/`. [Replay protocol](docs/s3-policy-replay.md) |
[Multi-seed benchmark](docs/s3-multiseed-benchmark.md) |
[AWS rate audit](docs/aws-s3-benchmark-rates.md)

### Forecast lab

The [guide review walkthrough](docs/forecast-lab-review.md) covers the model dashboard, saved incremental replay, evaluation, and the local fallback. Open [Forecast lab locally](http://127.0.0.1:8765/#forecast) after applying Django migrations and starting the server.

### AWS operational pilot

The [AWS pilot guide](docs/aws-operational-pilot.md) documents incremental CloudTrail ingestion, object-level forecasting, and the storage review queue, with a reproducible synthetic example.

### Tests and deployment

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
.\.venv\Scripts\python.exe .\manage.py test capstone
```

Use [PythonAnywhere](docs/pythonanywhere.md) for the free faculty demo. Extend
the web app before the expiry shown in the Web tab. The [Render blueprint](render.yaml)
uses paid hosting and PostgreSQL. For CSV schemas and CLI options, see the
[external input documentation](docs/external-data-import.md).
