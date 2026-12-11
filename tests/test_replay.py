from datetime import datetime
from decimal import Decimal

from replay.setup import seed_demo


TRADING_DATE = "2026-12-01"


def replay_at(client, time):
    response = client.get(
        "/replay",
        params={"trading_date": TRADING_DATE, "as_of": f"{TRADING_DATE}T{time}+05:30"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_correction_is_visible_only_after_receipt(client):
    # Both revisions are already in PostgreSQL when the earlier request arrives.
    earlier = replay_at(client, "18:30:00")
    assert earlier["alerts"] == []
    [original] = earlier["decisions"]
    assert original["symbol"] == "DEMO"
    assert original["source_revision"] == 1
    assert Decimal(str(original["close_price"])) == 99
    assert datetime.fromisoformat(original["received_at"]) == datetime.fromisoformat(
        "2026-12-01T18:29:00+05:30"
    )

    later = replay_at(client, "18:45:00")
    [alert] = later["alerts"]
    assert alert["symbol"] == "DEMO"
    assert alert["source_revision"] == 2
    assert Decimal(str(alert["close_price"])) == 101
    assert datetime.fromisoformat(alert["received_at"]) == datetime.fromisoformat(
        "2026-12-01T18:40:00+05:30"
    )
    assert replay_at(client, "18:30:00") == earlier


def test_highest_available_revision_wins_when_deliveries_arrive_out_of_order(client, connection):
    prior = replay_at(client, "18:45:00")
    connection.execute(
        """
        INSERT INTO price_revisions (symbol, trading_date, source_revision, close_price, received_at)
        VALUES ('DEMO', '2026-12-01', 4, 100, '2026-12-01T18:50:00+05:30'),
               ('DEMO', '2026-12-01', 3, 120, '2026-12-01T18:55:00+05:30')
        """
    )

    assert replay_at(client, "18:45:00") == prior
    for time in ("18:50:00", "18:55:00"):
        result = replay_at(client, time)
        [selected] = result["decisions"]
        assert selected["source_revision"] == 4
        assert Decimal(str(selected["close_price"])) == 100
        assert result["alerts"] == []


def test_seeding_twice_keeps_both_original_rows(connection):
    seed_demo(connection)
    rows = connection.execute(
        "SELECT source_revision, close_price FROM price_revisions ORDER BY source_revision"
    ).fetchall()
    assert rows == [
        {"source_revision": 1, "close_price": Decimal("99")},
        {"source_revision": 2, "close_price": Decimal("101")},
    ]
