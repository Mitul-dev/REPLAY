"""Create replay tables and load the deterministic DEMO feed."""

from psycopg import Connection

from replay.db import connect
from replay.jobs import initialize_jobs


def initialize_schema(conn: Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_revisions (
            symbol          text          NOT NULL,
            trading_date    date          NOT NULL,
            source_revision integer       NOT NULL CHECK (source_revision > 0),
            close_price     numeric(12,2) NOT NULL CHECK (close_price >= 0),
            received_at     timestamptz   NOT NULL,
            PRIMARY KEY (symbol, trading_date, source_revision)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS price_revisions_replay_idx
        ON price_revisions (trading_date, symbol, source_revision DESC)
        INCLUDE (received_at, close_price)
    """)
    initialize_jobs(conn)


def seed_demo(conn: Connection) -> None:
    conn.execute("""
        INSERT INTO price_revisions
            (symbol, trading_date, source_revision, close_price, received_at)
        VALUES
            ('DEMO', '2026-12-01', 1,  99.00, '2026-12-01 18:29:00+05:30'),
            ('DEMO', '2026-12-01', 2, 101.00, '2026-12-01 18:40:00+05:30')
        ON CONFLICT (symbol, trading_date, source_revision) DO NOTHING
    """)


if __name__ == "__main__":
    with connect() as connection:
        initialize_schema(connection)
        seed_demo(connection)
    print("DEMO revisions 1 and 2 are ready for trading date 2026-12-01.")
