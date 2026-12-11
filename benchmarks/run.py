"""Run from the project root with python -m benchmarks.run."""

import json
import math
import os
import platform
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from time import perf_counter_ns
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from benchmarks.reference import FeedRow, reference_replay
from replay.engine import replay_screen
from replay.setup import initialize_schema


READERS = 20
SEED = 20261201
IST = timezone(timedelta(hours=5, minutes=30))
MINUTE_OFFSETS = (-9, 0, 1, 5, 10, 11, 16, 22, 27, 34, 42, 55)


def workload():
    rng = random.Random(SEED)
    rows = []
    cases = []
    day = date(2026, 12, 1)
    for _ in range(50):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        first_demo = datetime.combine(day, time(18, 29), IST)
        cases.extend((day, first_demo + timedelta(minutes=m)) for m in MINUTE_OFFSETS)
        for stock in range(200):
            symbol = f"STK{stock:03d}" if stock else "DEMO"
            for revision in range(1, 11):
                price = Decimal(rng.randint(8000, 12000)).scaleb(-2)
                # Delivery jitter lets older source versions arrive after newer ones.
                delay = timedelta(seconds=rng.randint(0, 8 * 60))
                received = first_demo + timedelta(minutes=-8 + 4 * (revision - 1)) + delay
                if symbol == "DEMO":
                    if revision == 1:
                        received, price = first_demo, Decimal("99.00")
                    elif revision == 2:
                        received, price = first_demo + timedelta(minutes=11), Decimal("101.00")
                    else:
                        received = first_demo + timedelta(minutes=17 + 4 * (revision - 3)) + delay
                rows.append(FeedRow(symbol, day, revision, price, received))
        day += timedelta(days=1)
    return rows, cases


@contextmanager
def benchmark_schema(url, rows):
    name = sql.Identifier(f"replay_bench_{uuid4().hex}")
    use_schema = sql.SQL("SET search_path TO {}").format(name)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        try:
            admin.execute(use_schema)
            initialize_schema(admin)
            with admin.cursor().copy(
                "COPY price_revisions (symbol, trading_date, source_revision, close_price, "
                "received_at) FROM STDIN"
            ) as copy:
                for row in rows:
                    copy.write_row(row)
            admin.execute("VACUUM ANALYZE price_revisions")
            count = admin.execute("SELECT count(*) FROM price_revisions").fetchone()[0]
            if count != 100_000:
                raise RuntimeError(f"Expected 100000 revisions, found {count}")
            version = admin.execute("SHOW server_version").fetchone()[0]
            yield use_schema, version
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


def returned_rows(revisions, trading_date):
    return [
        FeedRow(row.symbol, trading_date, row.source_revision, row.close_price, row.received_at)
        for row in revisions
    ]


def run_reader(url, use_schema, barrier, cases, expected):
    times_ms = []
    query_errors = 0
    mismatches = 0
    first_issue = None
    try:
        with psycopg.connect(url, autocommit=True, row_factory=dict_row) as conn:
            conn.execute(use_schema)
            with conn.transaction():
                replay_screen(conn, *cases[0])  # One unmeasured warm-up per connection.
            barrier.wait(timeout=60)
            for day, cutoff in cases:
                start = perf_counter_ns()
                try:
                    with conn.transaction():
                        actual = replay_screen(conn, day, cutoff)
                except Exception as exc:
                    query_errors += 1
                    first_issue = first_issue or f"{day} {cutoff}: {type(exc).__name__}: {exc}"
                    continue
                times_ms.append((perf_counter_ns() - start) / 1_000_000)
                decisions, alerts = expected[day, cutoff]
                if (
                    actual.trading_date != day
                    or actual.as_of != cutoff
                    or returned_rows(actual.decisions, day) != decisions
                    or returned_rows(actual.alerts, day) != alerts
                ):
                    mismatches += 1
                    first_issue = first_issue or f"Reference mismatch at {day} {cutoff}"
    except BaseException:
        barrier.abort()  # Unblock peers if a connection or warm-up fails.
        raise
    return times_ms, query_errors, mismatches, first_issue


def main():
    url = os.environ["REPLAY_DATABASE_URL"]
    rows, distinct_cases = workload()
    expected = {case: reference_replay(rows, *case) for case in distinct_cases}
    schedule = distinct_cases * 2
    random.Random(SEED + 1).shuffle(schedule)
    barrier = threading.Barrier(READERS)
    with benchmark_schema(url, rows) as (use_schema, version):
        with ThreadPoolExecutor(max_workers=READERS) as pool:
            futures = [
                pool.submit(run_reader, url, use_schema, barrier, schedule[i::READERS], expected)
                for i in range(READERS)
            ]
            outcomes = [future.result() for future in futures]

    times = sorted(ms for samples, _, _, _ in outcomes for ms in samples)
    errors = sum(item[1] for item in outcomes)
    mismatches = sum(item[2] for item in outcomes)
    attempts = len(schedule)
    report = {
        "postgresql": version,
        "python": platform.python_version(),
        "psycopg": psycopg.__version__,
        "platform": platform.platform(),
        "seed": SEED,
        "revisions": len(rows),
        "concurrent_readers": READERS,
        "distinct_date_cutoff_pairs": len(distinct_cases),
        "measured_requests": attempts,
        "matching_responses": len(times) - mismatches,
        "query_errors": errors,
        "reference_mismatches": mismatches,
        "error_rate_percent": round(100 * (errors + mismatches) / attempts, 3),
        "p95_ms": round(times[math.ceil(0.95 * len(times)) - 1], 3) if times else None,
    }
    print(json.dumps(report, indent=2))
    if errors or mismatches:
        raise SystemExit(next(issue for _, _, _, issue in outcomes if issue))


if __name__ == "__main__":
    main()
