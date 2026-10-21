from __future__ import annotations

from datetime import datetime, timezone

from paperlab.kalshi import Market
from paperlab.ledger import Ledger
from paperlab.strategy import Pick


def make_pick(event_ticker: str = "EVENT") -> Pick:
    return Pick(
        strategy="model",
        event_ticker=event_ticker,
        series_ticker="KXATPMATCH",
        tour="atp",
        title="Alice vs Bob",
        tournament="Lyon",
        surface="Hard",
        start_time=datetime.now(timezone.utc).isoformat(),
        market_ticker="ALICE-YES",
        player="Alice",
        side="yes",
        entry_price=0.50,
        entry_fee=0.035,
        fair_prob=0.50,
        model_prob=0.58,
        edge=0.08,
        ev=0.10,
        stake=1.0,
        model_version="test",
    )


def make_market(result: str = "yes") -> Market:
    return Market(
        ticker="ALICE-YES",
        event_ticker="EVENT",
        series_ticker="KXATPMATCH",
        player="Alice",
        yes_bid=0.60,
        yes_ask=0.62,
        no_bid=0.38,
        no_ask=0.40,
        last_price=0.61,
        volume=1000,
        open_interest=500,
        status="finalized",
        result=result,
        start_time=datetime.now(timezone.utc),
        rules_primary="",
        raw={},
    )


def test_place_and_settle(ctx) -> None:
    with Ledger(ctx) as ledger:
        ok, reason = ledger.place_pick(make_pick())
        assert ok, reason
        assert ledger.current_bankroll() == 100.0 - 1.0 - 0.035
        assert ledger.open_exposure() == 1.0
        bet = ledger.open_bets()[0]
        assert ledger.capture_closing(bet, make_market())
        bet = ledger.open_bets()[0]
        assert ledger.settle(bet, make_market("yes"))
        assert ledger.current_bankroll() > 100.0
        assert ledger.open_bets() == []
        assert ledger.status()["settled_bets"] == 1


def test_duplicate_pick(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        ok, reason = ledger.place_pick(make_pick())
        assert not ok
        assert reason == "duplicate"


def test_losing_bet(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        bet = ledger.open_bets()[0]
        assert ledger.settle(bet, make_market("no"))
        assert ledger.current_bankroll() < 100.0
        assert ledger.realized_pnl() < 0


def test_stop_below(ctx) -> None:
    ctx.config.bankroll.starting = 50.0
    with Ledger(ctx) as ledger:
        ok, reason = ledger.place_pick(make_pick("EVENT2"))
        assert not ok
        assert reason == "stop_below"


def test_cycle_run(ctx) -> None:
    with Ledger(ctx) as ledger:
        run_id = ledger.begin_cycle()
        ledger.finish_cycle(run_id, "success", "ok")
        last = ledger.last_cycle()
        assert last is not None
        assert last["status"] == "success"
        assert last["message"] == "ok"
        assert last["finished_at"]
