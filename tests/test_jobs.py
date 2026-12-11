from uuid import uuid4

import pytest
from psycopg import sql

from replay.db import connect
from replay.jobs import JobRequest, submit_job
from replay.setup import initialize_schema, seed_demo
from replay.worker import claim_next, process_claim, run_once


LATE_SCREEN = {"trading_date": "2026-12-01", "as_of": "2026-12-01T18:45:00+05:30"}


def test_worker_saves_the_same_alert_as_an_interactive_replay(client, connection):
    response = client.post("/jobs", json=LATE_SCREEN)
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "queued"
    assert job["result"] is None

    assert run_once(connection)
    completed = client.get(f"/jobs/{job['id']}")
    assert completed.status_code == 200
    assert completed.json()["status"] == "succeeded"
    expected = client.get("/replay", params=LATE_SCREEN).json()
    result = completed.json()["result"]
    assert result["alerts"] == expected["alerts"]
    assert result["decisions"] == expected["decisions"]
    assert result["alerts"][0]["source_revision"] == 2
    assert not run_once(connection)


def test_job_reports_a_sql_failure_and_worker_can_continue(client, connection):
    job_id = client.post("/jobs", json=LATE_SCREEN).json()["id"]
    # Make the replay query fail inside this test's isolated schema.
    connection.execute("ALTER TABLE price_revisions RENAME TO unavailable_prices")
    assert run_once(connection)
    failed = client.get(f"/jobs/{job_id}").json()
    assert failed["status"] == "failed"
    assert failed["error"]
    assert failed["result"] is None

    connection.execute("ALTER TABLE unavailable_prices RENAME TO price_revisions")
    next_id = client.post("/jobs", json=LATE_SCREEN).json()["id"]
    assert run_once(connection)
    assert client.get(f"/jobs/{next_id}").json()["status"] == "succeeded"
    assert client.get(f"/jobs/{job_id}").json() == failed


def test_unknown_job_and_ambiguous_cutoff(client):
    assert client.get(f"/jobs/{uuid4()}").status_code == 404
    response = client.post("/jobs", json={**LATE_SCREEN, "as_of": "2026-12-01T18:45:00"})
    assert response.status_code == 422


@pytest.fixture
def workers():
    # Two sessions need a committed schema to see each other's row locks and updates.
    schema = sql.Identifier(f"replay_workers_{uuid4().hex}")
    with connect() as first, connect() as second:
        first.autocommit = second.autocommit = True
        first.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            for conn in (first, second):
                conn.execute(sql.SQL("SET search_path TO {}").format(schema))
                conn.execute("SET lock_timeout TO '2s'")
            initialize_schema(first)
            seed_demo(first)
            yield first, second
        finally:
            first.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def test_two_workers_skip_active_work_and_recover_an_abandoned_claim(workers):
    first, second = workers
    job = submit_job(JobRequest(**LATE_SCREEN), first)
    old_claim = claim_next(first)
    assert old_claim.id == job.id
    assert second.execute("SELECT status FROM replay_jobs").fetchone()["status"] == "running"
    assert claim_next(second) is None

    # Advance the recovery deadline without making the test sleep for 30 seconds.
    first.execute("UPDATE replay_jobs SET lease_until = clock_timestamp() - interval '1 second'")
    with first.transaction():
        first.execute("SELECT id FROM replay_jobs FOR UPDATE")
        assert claim_next(second) is None

    # With the old lock gone, the replacement worker gets a new attempt number.
    new_claim = claim_next(second)
    assert new_claim.id == old_claim.id
    assert new_claim.attempt == old_claim.attempt + 1
    process_claim(first, old_claim)
    assert second.execute("SELECT status FROM replay_jobs").fetchone()["status"] == "running"
    process_claim(second, new_claim)
    finished = first.execute("SELECT status, result FROM replay_jobs").fetchone()
    assert finished["status"] == "succeeded"
    assert finished["result"]["alerts"][0]["source_revision"] == 2
