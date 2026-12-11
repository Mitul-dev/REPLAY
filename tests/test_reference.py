from datetime import date, datetime
from decimal import Decimal

from benchmarks.reference import FeedRow, reference_replay


def test_python_reference_selects_the_highest_visible_revision_in_any_input_order():
    day = date(2026, 12, 1)

    def row(revision, price, time, trading_date=day):
        received = datetime.fromisoformat(f"2026-12-01T{time}:00+05:30")
        return FeedRow("DEMO", trading_date, revision, Decimal(price), received)

    original = row(1, "99", "18:29")
    corrected = row(3, "101", "18:40")
    late = row(2, "150", "18:42")
    at_threshold = row(4, "100", "18:46")
    other_date = row(5, "999", "18:25", date(2026, 11, 30))
    rows = [at_threshold, late, corrected, original, other_date]

    assert reference_replay(rows, day, original.received_at) == ([original], [])
    assert reference_replay(rows, day, corrected.received_at) == ([corrected], [corrected])
    assert reference_replay(reversed(rows), day, late.received_at) == ([corrected], [corrected])
    assert reference_replay(rows, day, at_threshold.received_at) == ([at_threshold], [])
