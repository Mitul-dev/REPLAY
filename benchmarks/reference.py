"""Plain Python specification of what a replay should return."""

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple


class FeedRow(NamedTuple):
    symbol: str
    trading_date: date
    source_revision: int
    close_price: Decimal
    received_at: datetime


def reference_replay(rows: Iterable[FeedRow], trading_date: date, cutoff: datetime):
    """Scan the feed and keep the highest eligible version for each symbol."""
    latest: dict[str, FeedRow] = {}
    for row in rows:
        if row.trading_date != trading_date or row.received_at > cutoff:
            continue
        current = latest.get(row.symbol)
        if current is None or row.source_revision > current.source_revision:
            latest[row.symbol] = row

    decisions = [latest[symbol] for symbol in sorted(latest)]
    alerts = [row for row in decisions if row.close_price > Decimal("100.00")]
    return decisions, alerts
