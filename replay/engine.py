from datetime import date, datetime
from decimal import Decimal

from psycopg import Connection
from pydantic import AwareDatetime, BaseModel

ALERT_THRESHOLD = Decimal("100.00")


class Revision(BaseModel):
    symbol: str
    source_revision: int
    close_price: Decimal
    received_at: datetime


class ReplayResult(BaseModel):
    trading_date: date
    as_of: AwareDatetime
    decisions: list[Revision]
    alerts: list[Revision]


def lock_day(conn: Connection, trading_date: date, *, for_write: bool = False) -> None:
    # Readers can overlap. A new receipt is stamped only after preceding readers
    # finish, and later readers wait until that receipt has actually committed.
    if for_write:
        conn.execute("SELECT pg_advisory_xact_lock(721985, %s)", (trading_date.toordinal(),))
    else:
        conn.execute("SELECT pg_advisory_xact_lock_shared(721985, %s)", (trading_date.toordinal(),))


def replay_screen(conn: Connection, trading_date: date, as_of: datetime) -> ReplayResult:
    lock_day(conn, trading_date)
    rows = conn.execute(
        """
        SELECT DISTINCT ON (symbol) symbol, source_revision, close_price, received_at
        FROM price_revisions
        WHERE trading_date = %(trading_date)s
          AND received_at <= %(as_of)s
        ORDER BY symbol, source_revision DESC
        """,
        {"trading_date": trading_date, "as_of": as_of},
    )
    decisions = [Revision(**row) for row in rows]
    alerts = [revision for revision in decisions if revision.close_price > ALERT_THRESHOLD]
    return ReplayResult(trading_date=trading_date, as_of=as_of, decisions=decisions, alerts=alerts)
