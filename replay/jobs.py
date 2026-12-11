"""Submit a replay and read the result saved by the worker."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from psycopg import Connection
from pydantic import AwareDatetime, BaseModel

from replay.access import require_write_access
from replay.db import get_connection
from replay.engine import ReplayResult


router = APIRouter(prefix="/jobs", tags=["Replay jobs"])
Database = Annotated[Connection, Depends(get_connection)]
JOB_FIELDS = "id, trading_date, as_of, status, created_at, result, error"


class JobRequest(BaseModel):
    trading_date: date
    as_of: AwareDatetime


class ReplayJob(JobRequest):
    id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: datetime
    result: ReplayResult | None
    error: str | None


def initialize_jobs(conn: Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS replay_jobs (
            id           uuid PRIMARY KEY,
            trading_date date NOT NULL,
            as_of        timestamptz NOT NULL,
            status       text NOT NULL DEFAULT 'queued'
                         CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
            created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
            attempt      integer NOT NULL DEFAULT 0,
            lease_until  timestamptz,
            result       jsonb,
            error        text
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS replay_jobs_pending ON replay_jobs (created_at, id)
        WHERE status IN ('queued', 'running')
    """)


@router.post("", status_code=202, dependencies=[Depends(require_write_access)])
def submit_job(request: JobRequest, conn: Database) -> ReplayJob:
    # Commit before HTTP 202 so an immediate poll from another connection can see it.
    with conn.transaction():
        row = conn.execute(
            f"""
            INSERT INTO replay_jobs (id, trading_date, as_of)
            VALUES (%s, %s, %s)
            RETURNING {JOB_FIELDS}
            """,
            (uuid4(), request.trading_date, request.as_of),
        ).fetchone()
    return ReplayJob(**row)


@router.get("/{job_id}")
def get_job(job_id: UUID, conn: Database) -> ReplayJob:
    row = conn.execute(
        f"SELECT {JOB_FIELDS} FROM replay_jobs WHERE id = %s", (job_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Replay job was not found.")
    return ReplayJob(**row)
