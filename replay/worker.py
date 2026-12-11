"""Process queued replays in a Python process separate from the API."""

import argparse
import logging
import time
from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg import Connection
from psycopg.types.json import Jsonb

from replay.db import connect
from replay.engine import replay_screen


log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claim:
    id: UUID
    attempt: int


def claim_next(conn: Connection) -> Claim | None:
    """Commit a claim so readers can see 'running' before the replay finishes."""
    with conn.transaction():
        row = conn.execute("""
            WITH next_job AS (
                SELECT id FROM replay_jobs
                WHERE status = 'queued'
                   OR (status = 'running' AND lease_until <= clock_timestamp())
                ORDER BY created_at, id
                LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE replay_jobs AS job
            SET status = 'running', attempt = job.attempt + 1,
                lease_until = clock_timestamp() + interval '30 seconds'
            FROM next_job
            WHERE job.id = next_job.id
            RETURNING job.id, job.attempt
        """).fetchone()
    return Claim(**row) if row else None


def process_claim(conn: Connection, claim: Claim) -> None:
    with conn.transaction():
        # A stale worker cannot start after another worker reclaimed the job.
        # Holding this row lock makes active jobs safe even on runs longer than the lease.
        job = conn.execute(
            """
            SELECT trading_date, as_of FROM replay_jobs
            WHERE id = %s AND status = 'running' AND attempt = %s
            FOR UPDATE
            """,
            (claim.id, claim.attempt),
        ).fetchone()
        if job is None:
            return
        try:
            # A savepoint lets us record a failed status after a SQL error.
            with conn.transaction():
                result = replay_screen(conn, job["trading_date"], job["as_of"])
                conn.execute(
                    """
                    UPDATE replay_jobs SET status = 'succeeded', result = %s, lease_until = NULL
                    WHERE id = %s
                    """,
                    (Jsonb(result.model_dump(mode="json")), claim.id),
                )
        except Exception:
            log.exception("Replay job %s failed", claim.id)
            conn.execute(
                """
                UPDATE replay_jobs SET status = 'failed', error = %s, lease_until = NULL
                WHERE id = %s
                """,
                ("Replay failed. Consult the worker log for this job ID.", claim.id),
            )


def run_once(conn: Connection) -> bool:
    claim = claim_next(conn)
    if claim is None:
        return False
    process_claim(conn, claim)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Check for one job, then exit.")
    args = parser.parse_args()
    while True:
        try:
            with connect() as conn:
                while True:
                    processed = run_once(conn)
                    if args.once:
                        return
                    if not processed:
                        time.sleep(1)
        except psycopg.OperationalError:
            if args.once:
                raise
            log.exception("PostgreSQL connection failed. Reconnecting in two seconds.")
            time.sleep(2)


if __name__ == "__main__":
    main()
