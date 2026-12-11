import os
from collections.abc import Iterator

import psycopg
from psycopg.rows import dict_row


def connect():
    """Open a connection to the database shared by the setup command and API."""
    url = os.environ.get("REPLAY_DATABASE_URL")
    if not url:
        raise RuntimeError("Set REPLAY_DATABASE_URL before starting the replay engine.")
    return psycopg.connect(url, row_factory=dict_row)


def get_connection() -> Iterator[psycopg.Connection]:
    with connect() as conn:
        yield conn
