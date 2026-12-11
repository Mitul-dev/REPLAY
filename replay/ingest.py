from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from replay.access import require_write_access
from replay.db import get_connection
from replay.engine import Revision, lock_day

router = APIRouter()
Symbol = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32,
                                          pattern=r"^[A-Z0-9][A-Z0-9._-]*$")]


class FeedRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: Symbol
    trading_date: date
    source_revision: int = Field(gt=0, le=2_147_483_647)
    close_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False)


@router.post("/revisions", status_code=201, dependencies=[Depends(require_write_access)],
             responses={200: {"description": "An identical revision was already received"},
                        409: {"description": "This source revision already has a different price"}})
def receive_revision(feed: FeedRevision, response: Response,
                     conn: Annotated[Connection, Depends(get_connection, scope="function")]) -> Revision:
    lock_day(conn, feed.trading_date, for_write=True)
    data = feed.model_dump()
    row = conn.execute("""
        INSERT INTO price_revisions (symbol, trading_date, source_revision, close_price, received_at)
        VALUES (%(symbol)s, %(trading_date)s, %(source_revision)s, %(close_price)s, clock_timestamp())
        ON CONFLICT (symbol, trading_date, source_revision) DO NOTHING
        RETURNING symbol, source_revision, close_price, received_at
    """, data).fetchone()
    if row is None:
        row = conn.execute("""
            SELECT symbol, source_revision, close_price, received_at FROM price_revisions
            WHERE symbol = %(symbol)s AND trading_date = %(trading_date)s
              AND source_revision = %(source_revision)s
        """, data).fetchone()
        if row["close_price"] != feed.close_price:
            raise HTTPException(409, "This source revision already has another price. Send a new revision number.")
        response.status_code = 200
    return Revision(**row)
