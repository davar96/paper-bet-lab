from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.kalshi import Event, Market
from paperlab.ledger import Ledger


def market(player: str, ticker: str, bid: float, ask: float) -> Market:
    return Market(
        ticker=ticker,
        event_ticker="EVENT",
        series_ticker="KXATPMATCH",
        player=player,
        yes_bid=bid,
        yes_ask=ask,
        no_bid=1 - ask,
        no_ask=1 - bid,
        last_price=(bid + ask) / 2,
        volume=1000,
        open_interest=500,
        status="active",
        result="",
        start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
        rules_primary="",
        raw={},
    )


def event() -> Event:
    return Event(
        event_ticker="EVENT",
        series_ticker="KXATPMATCH",
        tour="atp",
        title="Alice vs Bob",
        tournament="Lyon",
        start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
        markets=(
            market("Alice", "ALICE", 0.50, 0.52),
            market("Bob", "BOB", 0.48, 0.50),
        ),
    )


def test_prediction_lifecycle(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.log_predictions(
            event(), {"Alice": 0.60, "Bob": 0.40}, "v2-test", "tennis_v2_model"
        ) == 2
        assert ledger.log_predictions(
            event(), {"Alice": 0.60, "Bob": 0.40}, "v2-test", "tennis_v2_model"
        ) == 0
        rows = ledger.open_predictions()
        assert len(rows) == 2
        active = market("Alice", "ALICE", 0.55, 0.57)
        assert ledger.capture_prediction_closing("ALICE", active) == 1
        settled = market("Alice", "ALICE", 0.60, 0.62)
        settled = Market(**{**settled.__dict__, "result": "yes"})
        assert ledger.settle_predictions(settled) == 1
        stored = [row for row in ledger.all_predictions() if row["market_ticker"] == "ALICE"]
        assert stored[0]["status"] == "settled"
        assert stored[0]["closing_price"] == 0.56
        assert stored[0]["result"] == "yes"
