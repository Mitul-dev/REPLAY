from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Connection
from pydantic import AwareDatetime

from replay import ingest, jobs
from replay.access import write_mode
from replay.db import get_connection
from replay.engine import ReplayResult, Revision, lock_day, replay_screen

app = FastAPI(title="Historical Alert Replay Engine", version="1.0")
app.include_router(ingest.router)
app.include_router(jobs.router)

STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
Database = Annotated[Connection, Depends(get_connection)]


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health(conn: Database) -> dict:
    conn.execute("SELECT 1 FROM price_revisions LIMIT 0")
    conn.execute("SELECT 1 FROM replay_jobs LIMIT 0")
    return {"status": "ok"}


@app.get("/capabilities")
def capabilities() -> dict:
    return {"write_mode": write_mode()}


@app.get("/replay")
def historical_screen(trading_date: date, as_of: AwareDatetime, conn: Database) -> ReplayResult:
    return replay_screen(conn, trading_date, as_of)


@app.get("/revisions/{symbol}")
def revision_history(symbol: ingest.Symbol, trading_date: date, as_of: AwareDatetime,
                     conn: Database) -> list[Revision]:
    lock_day(conn, trading_date)
    rows = conn.execute("""
        SELECT symbol, source_revision, close_price, received_at FROM price_revisions
        WHERE symbol = %s AND trading_date = %s AND received_at <= %s
        ORDER BY received_at, source_revision
    """, (symbol, trading_date, as_of))
    return [Revision(**row) for row in rows]
