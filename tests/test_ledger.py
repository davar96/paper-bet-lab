from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.kalshi import Market
from paperlab.ledger import Ledger
from paperlab.strategy import Pick

START = datetime.now(timezone.utc) + timedelta(hours=6)


def make_pick(event_ticker: str = "EVENT") -> Pick:
    return Pick(
        strategy="model",
        event_ticker=event_ticker,
        series_ticker="KXATPMATCH",
        tour="atp",
        title="Alice vs Bob",
        tournament="Lyon",
        surface="Hard",
        start_time=START.isoformat(),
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
        event_start_time=START.isoformat(),
        event_start_source="test",
    )


def make_market(result: str = "yes", status: str = "finalized") -> Market:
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
        status=status,
        result=result,
        start_time=START,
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
        assert ledger.capture_closing(bet, make_market(result="", status="active"))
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
    ctx.config.sleeves.stop_below = 100.0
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


def test_sleeve_bankrolls(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.current_bankroll("tennis_elo") == 100.0
        assert ledger.place_pick(make_pick())[0]
        assert ledger.current_bankroll("tennis_elo") == 100.0 - 1.0 - 0.035
        assert ledger.current_bankroll("tennis_favorite") == 100.0
        assert "tennis_elo" in ledger.configured_sleeves()


def test_multiple_rule_sleeves_same_event(ctx) -> None:
    from datetime import timedelta

    from paperlab.kalshi import Event
    from paperlab.strategy import build_rule_pick

    event = Event(
        event_ticker="EVENT",
        series_ticker="KXATPMATCH",
        tour="atp",
        title="Alice vs Bob",
        tournament="Lyon",
        start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
        markets=(
            Market(
                ticker="ALICE-YES", event_ticker="EVENT", series_ticker="KXATPMATCH",
                player="Alice", yes_bid=0.50, yes_ask=0.52, no_bid=0.48,
                no_ask=0.50, last_price=0.51, volume=1000, open_interest=500,
                status="active", result="",
                start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
                rules_primary="", raw={},
            ),
            Market(
                ticker="BOB-YES", event_ticker="EVENT", series_ticker="KXATPMATCH",
                player="Bob", yes_bid=0.48, yes_ask=0.50, no_bid=0.50,
                no_ask=0.52, last_price=0.49, volume=1000, open_interest=500,
                status="active", result="",
                start_time=datetime.now(timezone.utc) + timedelta(minutes=60),
                rules_primary="", raw={},
            ),
        ),
    )
    with Ledger(ctx) as ledger:
        favorite = build_rule_pick(event, "favorite", ctx.config, "test")
        underdog = build_rule_pick(event, "underdog", ctx.config, "test")
        assert favorite is not None and underdog is not None
        assert ledger.place_pick(favorite)[0]
        assert ledger.place_pick(underdog)[0]
        assert ledger.current_bankroll("tennis_favorite") < 100.0
        assert ledger.current_bankroll("tennis_underdog") < 100.0


def test_scalar_settlement(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        bet = ledger.open_bets()[0]
        market = make_market(result="scalar")
        market = Market(**{**market.__dict__, "settlement_value": 0.25})
        assert ledger.settle(bet, market)
        settled = ledger.all_bets()[0]
        assert settled["status"] == "settled"
        assert settled["result"] == "scalar"
        assert settled["settlement_value"] == 0.25
        assert settled["payout"] == 0.5


def test_capture_rejects_finalized_or_invalid_quote(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        bet = ledger.open_bets()[0]
        finalized = make_market(result="yes", status="finalized")
        assert not ledger.capture_closing(bet, finalized)
        invalid = Market(
            **{
                **make_market(result="", status="active").__dict__,
                "yes_bid": 0.0,
                "yes_ask": 1.0,
                "last_price": None,
            }
        )
        assert not ledger.capture_closing(bet, invalid)
        # A one-sided 0/1 quote marks a resolved market. Falling back to the
        # last trade would record a post-hoc price as a closing line.
        fallback = Market(
            **{
                **make_market(result="", status="active").__dict__,
                "yes_bid": 0.0,
                "yes_ask": 1.0,
                "last_price": 0.37,
            }
        )
        assert not ledger.capture_closing(bet, fallback)


def test_capture_rejects_in_play_quote(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        ledger.conn.execute(
            "UPDATE bets SET event_start_time = ? WHERE event_ticker = 'EVENT'",
            (datetime.now(timezone.utc).isoformat(),),
        )
        ledger.conn.commit()
        bet = ledger.open_bets()[0]
        assert not ledger.capture_closing(bet, make_market(result="", status="active"))
        assert ledger.late_closes() == []


def test_taker_fee_rounds_up_to_the_cent() -> None:
    from paperlab.strategy import taker_fee_fraction

    assert taker_fee_fraction(0.50, 1.0) == 0.04
    assert taker_fee_fraction(0.10, 1.0) == 0.07
    assert taker_fee_fraction(0.90, 1.0) == 0.01


def test_apply_closes_marks_in_play_capture_invalid(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        start = datetime.now(timezone.utc) + timedelta(hours=6)
        valid_at = (start - timedelta(hours=6)).isoformat()
        ledger.apply_closes(
            "ALICE-YES",
            {360: (0.55, valid_at)},
            event_start=start.isoformat(),
            source="candles",
            primary_horizon=360,
        )
        bet = ledger.all_bets()[0]
        assert bet["clv_valid"] == 1
        assert bet["clv_source"] == "candles"
        assert bet["clv"] == 0.55 - 0.50

        ledger.conn.execute(
            "UPDATE bets SET closing_price = NULL, clv = NULL, clv_valid = NULL"
        )
        ledger.conn.commit()
        late_at = (start + timedelta(minutes=10)).isoformat()
        ledger.apply_closes(
            "ALICE-YES",
            {360: (0.90, late_at)},
            event_start=start.isoformat(),
            source="candles",
            primary_horizon=360,
        )
        bet = ledger.all_bets()[0]
        assert bet["clv_valid"] == 0


def test_apply_closes_stores_multiple_horizons(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick())[0]
        start = datetime.now(timezone.utc) + timedelta(hours=30)
        ledger.apply_closes(
            "ALICE-YES",
            {
                1440: (0.52, (start - timedelta(hours=24)).isoformat()),
                360: (0.55, (start - timedelta(hours=6)).isoformat()),
                105: (0.58, (start - timedelta(minutes=105)).isoformat()),
            },
            event_start=start.isoformat(),
            source="candles",
            primary_horizon=360,
        )
        bet = ledger.all_bets()[0]
        assert bet["closing_price"] == 0.55
        assert bet["closing_price_24h"] == 0.52
        assert bet["closing_price_105m"] == 0.58


def test_void_sleeves_only_touches_named_sleeves(ctx) -> None:
    with Ledger(ctx) as ledger:
        assert ledger.place_pick(make_pick("EVENT-A"))[0]
        assert ledger.place_pick(make_pick("EVENT-B"))[0]
        ledger.conn.execute(
            "UPDATE bets SET sleeve = 'nba_model' WHERE event_ticker = 'EVENT-A'"
        )
        ledger.conn.execute(
            "UPDATE bets SET sleeve = 'tennis_elo' WHERE event_ticker = 'EVENT-B'"
        )
        ledger.conn.commit()

        assert ledger.void_sleeves([]) == []
        voided = ledger.void_sleeves(["nba_model"])
        assert len(voided) == 1

        assert [row["event_ticker"] for row in ledger.open_bets()] == ["EVENT-B"]
        row = ledger.conn.execute(
            "SELECT status, result, payout, profit FROM bets "
            "WHERE event_ticker = 'EVENT-A'"
        ).fetchone()
        assert row["status"] == "settled"
        assert row["result"] == "void"
        assert row["payout"] == 1.0
        assert abs(row["profit"] + 0.035) < 1e-9

        assert ledger.void_sleeves(["nba_model"]) == []
