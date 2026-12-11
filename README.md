# Historical Alert Replay Engine

What alert would a stock screener have shown at 6:30 PM if the feed corrected the price at 6:40 PM? This Python app reconstructs a screen from the revisions PostgreSQL had received by a chosen time. The FastAPI dashboard shows the price, source revision and receipt behind each decision. A separate Python worker runs the same replay as a background job.

## Try the DEMO replay

DEMO alerts when its closing price **exceeds ₹100**. Both revisions describe the close on December 1, 2026. Each row keeps its own *receipt time*, the instant the system learned that version of the price.

| Replay cutoff (IST) | Selected source revision | Received (IST) | Closing price | Alerts |
|---|---:|---|---:|---:|
| 6:30 PM | 1 | 6:29 PM | ₹99.00 | 0 |
| 6:45 PM | 2 | 6:40 PM | ₹101.00 | 1 |

From the project root in PowerShell, with Docker Desktop running in Linux container mode, start PostgreSQL, the API and the worker.

```powershell
docker compose up --build --wait
docker compose exec -T api python -m pytest -q
```

Open the [local dashboard](http://127.0.0.1:8000/). Select **6:30 PM**, then **6:45 PM**. Select **DEMO** in the results and expand **Inspect feed receipts** to see which messages had arrived. Use **Queue background replay** to run the selected cutoff through the worker. `docker compose down` stops the services and preserves the database volume.

To reproduce the two results directly, run these requests in PowerShell. `%2B` encodes the plus sign in the IST offset `+05:30`.

```powershell
$url = 'http://127.0.0.1:8000/replay?trading_date=2026-12-01&as_of=2026-12-01T'
foreach ($time in '18:30:00', '18:45:00') {
    $screen = Invoke-RestMethod "${url}${time}%2B05:30"
    $demo = $screen.decisions | Where-Object symbol -eq 'DEMO'
    [pscustomobject]@{
        Time = $time
        Revision = $demo.source_revision
        Close = $demo.close_price
        Alerts = $screen.alerts.Count
    }
}
```

Expect the two rows in the table above. `decisions` includes DEMO at both cutoffs. `alerts` contains DEMO only at the later cutoff.

## How a replay works

1. `seed_demo` saves both messages under the same symbol and trading date. The source revision is the feed's version number. It forms part of the primary key, so a correction gets its own row. Overwriting ₹99 with ₹101 while keeping the 6:29 receipt would create a false 6:30 alert. [Schema and DEMO seed](replay/setup.py)
2. `replay_screen` applies **`AND received_at <= %(as_of)s`**. This is the line that excludes the 6:40 correction from the 6:30 screen. `ORDER BY symbol, source_revision DESC` then puts the highest eligible version first, and `DISTINCT ON (symbol)` keeps that row. At 6:45 both revisions qualify and revision 2 wins, even if the feed delivers an older version later. [Replay query](replay/engine.py)
3. The engine applies `close_price > ALERT_THRESHOLD` to each selected revision. A close of exactly ₹100 produces zero alerts. The integration tests exercise the endpoint with both prices already stored, inspect the revision behind each answer and rerun the earlier cutoff. [Replay tests](tests/test_replay.py)

### Interview question

If the close fell from ₹101 to ₹99, what would go wrong if you filtered for `close_price > 100` *before* selecting the highest eligible revision?

## API and worker

| Endpoint | What it does |
|---|---|
| `GET /replay` | Supply `trading_date` and a time-zone-aware `as_of` to get the selected decisions and alerts. |
| `GET /revisions/{symbol}` | Inspect every receipt visible at that cutoff for the symbol and trading date. |
| `POST /revisions` | Submit `symbol`, `trading_date`, `source_revision` and `close_price`. PostgreSQL stamps the receipt. A new revision returns 201, an identical retry returns 200, and a conflicting price for an existing version returns 409. |
| `POST /jobs` | Send `trading_date` and `as_of` as JSON. A 202 response contains the new job ID. |
| `GET /jobs/{id}` | Inspect `queued`, `running`, `succeeded` or `failed` status. A succeeded job includes the saved replay result. |

The worker locks one available job at a time. Other workers skip that row. If its worker stops, a replacement can reclaim the job after the 30-second claim expires. An attempt number prevents a stale worker from overwriting the replacement's result. [Worker implementation](replay/worker.py) · [Two-worker recovery test](tests/test_jobs.py) · [Interactive API reference](http://127.0.0.1:8000/docs)

## Run natively on Windows

Use Python 3.12 and a running PostgreSQL 17 database. The database role needs permission to create tables. The tests and benchmark also create and remove their own schemas. Replace the example connection URL with your local settings. Run these commands from the project directory.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:REPLAY_DATABASE_URL = 'postgresql://USER:PASSWORD@127.0.0.1:5432/DATABASE'
.\.venv\Scripts\python.exe -m replay.setup
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn replay.main:app --host 127.0.0.1 --port 8000
```

Leave the API running. In a second PowerShell window in the project directory, set `REPLAY_DATABASE_URL` to the same value and start the worker.

```powershell
$env:REPLAY_DATABASE_URL = 'postgresql://USER:PASSWORD@127.0.0.1:5432/DATABASE'
.\.venv\Scripts\python.exe -m replay.worker
```

The suite currently reports `14 passed`. For an end-to-end check, run `py -3.12 .github/scripts/smoke.py` in a third window. It sends both HTTP requests and waits for a queued job to return the same result. Press Ctrl+C in the API and worker windows when finished.

## Benchmark

The December 11 run timed the replay transaction from start through commit. The measurement includes database reads and the Python alert rule. HTTP and JSON encoding are outside the timer. The p95 is the time within which 95% of the measured responses finished. Rerun with `docker compose exec -T api python -m benchmarks.run` or `.\.venv\Scripts\python.exe -m benchmarks.run` with `REPLAY_DATABASE_URL` set. [Dated results, hardware and methodology](benchmarks/results.md) · [Independent Python implementation](benchmarks/reference.py)

### Resume bullet

- Built a Python and PostgreSQL historical alert replay engine that matched an independent Python reference on all 1,200 requests, with 57.6 ms p95 replay latency and 0% errors across 100,000 synthetic price revisions and 20 concurrent readers in a local benchmark.

## CI and deployment

The GitHub Actions workflow builds the containers, runs pytest against PostgreSQL, checks both cutoffs and verifies background jobs over HTTP. A second smoke test checks public read-only mode. The deployment guide covers the database, web container, worker, HTTPS routing and post-deployment checks. [CI workflow](.github/workflows/ci.yml) · [Deployment guide](DEPLOY.md)
