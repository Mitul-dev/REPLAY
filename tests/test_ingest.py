from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from replay.db import connect, get_connection
from replay.main import app
from replay.setup import initialize_schema


DAY = "2026-11-30"  # The fixture's seeded DEMO rows belong to December 1.
FUTURE = "2100-01-01T00:00:00Z"


@pytest.fixture(autouse=True)
def local_write_mode(monkeypatch):
    monkeypatch.delenv("REPLAY_READ_ONLY", raising=False)
    monkeypatch.delenv("REPLAY_WRITE_TOKEN", raising=False)


def feed(revision=1, price="99.00", *, symbol="DEMO", day=DAY):
    return {"symbol": symbol, "trading_date": day, "source_revision": revision, "close_price": price}


def read_at(client, path, cutoff, day=DAY):
    response = client.get(path, params={"trading_date": day, "as_of": cutoff})
    assert response.status_code == 200, response.text
    return response.json()


def submit(client, data):
    response = client.post("/revisions", json=data)
    assert response.status_code == 201, response.text
    return response.json()


def test_retry_and_conflicting_price_keep_the_first_receipt(client, connection):
    before = connection.execute("SELECT clock_timestamp() AS instant").fetchone()["instant"]
    original = submit(client, feed())
    after = connection.execute("SELECT clock_timestamp() AS instant").fetchone()["instant"]
    assert before <= datetime.fromisoformat(original["received_at"]) <= after

    retry = client.post("/revisions", json=feed(price="99.0"))
    assert retry.status_code == 200
    assert retry.json() == original
    assert client.post("/revisions", json=feed(price="102.00")).status_code == 409
    assert read_at(client, "/revisions/DEMO", FUTURE) == [original]


def test_client_cannot_backdate_a_receipt(client):
    response = client.post("/revisions", json={**feed(), "received_at": "2000-01-01T00:00:00Z"})
    assert response.status_code == 422
    assert read_at(client, "/revisions/DEMO", FUTURE) == []


def test_replay_and_history_at_live_receipt_boundaries(client):
    first = submit(client, feed())
    instant = datetime.fromisoformat(first["received_at"])
    before = (instant - timedelta(microseconds=1)).isoformat()
    empty = read_at(client, "/replay", before)
    assert empty["decisions"] == empty["alerts"] == []
    assert read_at(client, "/revisions/DEMO", before) == []

    early_screen = read_at(client, "/replay", first["received_at"])
    assert early_screen["decisions"] == [first]
    assert early_screen["alerts"] == []

    correction = submit(client, feed(3, "101.00"))
    stale = submit(client, feed(2, "100.00"))
    for cutoff in (correction["received_at"], stale["received_at"]):
        screen = read_at(client, "/replay", cutoff)
        assert screen["decisions"] == screen["alerts"] == [correction]

    assert read_at(client, "/replay", first["received_at"]) == early_screen
    assert read_at(client, "/revisions/DEMO", correction["received_at"]) == [first, correction]
    assert read_at(client, "/revisions/DEMO", stale["received_at"]) == [first, correction, stale]


def test_history_filters_both_symbol_and_trading_date(client):
    expected = submit(client, feed())
    other_symbol = submit(client, feed(symbol="OTHER"))
    assert read_at(client, "/revisions/DEMO", FUTURE) == [expected]
    assert read_at(client, "/revisions/OTHER", FUTURE) == [other_symbol]
    seeded = read_at(client, "/revisions/DEMO", FUTURE, day="2026-12-01")
    assert [row["source_revision"] for row in seeded] == [1, 2]


def test_write_token_and_read_only_modes_protect_ingestion(client, monkeypatch):
    monkeypatch.setenv("REPLAY_WRITE_TOKEN", "test-only")
    for headers in ({}, {"Authorization": "Bearer incorrect"}):
        denied = client.post("/revisions", json=feed(), headers=headers)
        assert denied.status_code == 401
        assert denied.headers["www-authenticate"] == "Bearer"
    assert read_at(client, "/revisions/DEMO", FUTURE) == []

    trusted = {"Authorization": "Bearer test-only"}
    accepted = client.post("/revisions", json=feed(), headers=trusted)
    assert accepted.status_code == 201
    monkeypatch.setenv("REPLAY_READ_ONLY", "1")
    assert client.post("/revisions", json=feed(2, "101"), headers=trusted).status_code == 403
    assert read_at(client, "/revisions/DEMO", FUTURE) == [accepted.json()]


def test_concurrent_submissions_share_one_receipt(monkeypatch):
    # Both requests open their own PostgreSQL transaction before either can insert.
    schema = sql.Identifier(f"replay_ingest_test_{uuid4().hex}")
    use_schema = sql.SQL("SET LOCAL search_path TO {}").format(schema)
    together = Barrier(2)

    def independent_connection():
        with connect() as conn:
            conn.execute(use_schema)
            together.wait(timeout=10)
            yield conn

    def submit_once():
        with TestClient(app) as client:
            return client.post("/revisions", json=feed())

    with connect() as admin:
        admin.autocommit = True
        with admin.transaction():
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            admin.execute(use_schema)
            initialize_schema(admin)
        try:
            monkeypatch.setitem(app.dependency_overrides, get_connection, independent_connection)
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(submit_once) for _ in range(2)]
                first, second = [future.result() for future in futures]
            assert sorted([first.status_code, second.status_code]) == [200, 201]
            assert first.json() == second.json()
            with admin.transaction():
                admin.execute(use_schema)
                assert admin.execute("SELECT count(*) AS n FROM price_revisions").fetchone()["n"] == 1
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
