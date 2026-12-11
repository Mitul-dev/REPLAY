# Replay query benchmark

## Measured on December 11, 2026

| Metric | Result |
| --- | ---: |
| Revisions stored in PostgreSQL | 100,000 |
| Concurrent reader connections | 20 |
| Measured requests | 1,200 |
| p95 replay transaction latency | 57.561 ms |
| Query exceptions | 0 |
| Responses differing from the Python reference | 0 |
| Error rate | 0.00% |

Python and PostgreSQL ran on the same Windows 11 machine (build 26300), with
an AMD Ryzen 7 8845HS, 8 cores, 16 logical processors and 15.3 GiB of usable
physical memory. PostgreSQL was 17.12, Python was 3.12.6 and psycopg was 3.3.9.
The random seed was 20261201. An earlier run on December 8 with the same
workload recorded 36.224 ms p95, also with 1,200 matching responses and zero
errors. The table and resume bullet use the December 11 rerun.

**Resume bullet** — Built a Python and PostgreSQL historical alert replay engine
that matched an independent Python reference on all 1,200 requests, with 57.6 ms
p95 replay latency across 100,000 synthetic price revisions and 20 concurrent
readers in a local benchmark.

## Reproduce the run

Start the local PostgreSQL database, set `REPLAY_DATABASE_URL` to its connection
string, and run this from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m benchmarks.run
```

The database user needs permission to create a schema. The runner creates a
fresh schema with a random name and drops it after the readers finish, including
on a query failure. The existing DEMO rows stay available throughout the run.

## What the numbers measure

The runner loads 100,000 synthetic revisions covering 50 weekdays, 200 symbols
and 10 revisions per symbol per day. A fixed seed controls prices, delivery
delays and the request schedule. The DEMO close is ₹99 at 6:29 PM IST and ₹101
at 6:40 PM on each date. Other symbols have delays of up to eight minutes, so an
older revision can arrive after a newer one.

Each trading date has 12 cutoffs between 6:20 and 7:24 PM IST. These include
6:30, the instant of the 6:40 correction, and 6:45. The same 600 date/cutoff
pairs run twice in shuffled order. PostgreSQL updates the table statistics
before the run. Each of 20 reader threads opens its own connection and warms it
with one unmeasured request. All readers wait for one another before they start.
Each then issues 60 requests, one at a time.

The timer starts when the caller enters the read transaction and stops after
commit. It includes the shared trading-day lock, database round trips, fetching
rows, constructing Python models and applying the alert rule under concurrent load.
Schema setup, connection setup, the 20 warm-ups, HTTP, JSON serialization and
reference checks are outside the timer. Threads verify each result before
issuing their next request. This is a local, warm-workload measurement.

The **p95 latency** is the nearest-rank 95th percentile of returned responses.
For 1,200 returns this is the 1,140th latency after sorting from fastest to
slowest. **Error rate** is the percentage of attempted requests that raised an
exception or returned a result different from the reference.

The independent [Python replay](reference.py) scans the generated input, checks
the trading date and receipt time, and keeps the largest eligible source revision
per symbol. Each measured response must match its ordered decisions and alerts,
including the symbol, source revision, exact price and receipt instant. The
runner also checks the response's trading date and cutoff.
