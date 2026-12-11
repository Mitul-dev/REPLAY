import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from replay.main import app, get_connection
from replay.setup import initialize_schema, seed_demo

@pytest.fixture
def connection():
    """Roll back the test schema and all of its rows, even on a failed assertion."""
    schema = sql.Identifier(f"replay_test_{uuid4().hex}")
    with psycopg.connect(os.environ["REPLAY_DATABASE_URL"], row_factory=dict_row) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
            initialize_schema(conn)
            seed_demo(conn)
            yield conn


@pytest.fixture
def client(connection, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_connection, lambda: connection)
    with TestClient(app) as http_client:
        yield http_client
