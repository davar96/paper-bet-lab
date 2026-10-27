from __future__ import annotations

from datetime import datetime, timezone

from paperlab.kalshi import _events_from_markets, _parse_market


def raw_market(player: str, ticker: str) -> dict:
    return {
        "ticker": ticker,
        "event_ticker": "KXATPMATCH-26OCT21TEST",
        "series_ticker": "KXATPMATCH",
        "title": f"{player} wins",
        "yes_sub_title": player,
        "yes_bid_dollars": "0.50",
        "yes_ask_dollars": "0.52",
        "no_bid_dollars": "0.48",
        "no_ask_dollars": "0.50",
        "last_price_dollars": "0.51",
        "volume_fp": "1000",
        "open_interest_fp": "500",
        "status": "active",
        "result": "",
        "occurrence_datetime": "2026-10-21T21:10:00Z",
        "close_time": "2026-10-21T21:00:00Z",
        "settlement_value_dollars": "0.2500",
        "rules_primary": (
            "If Alice wins the Alice vs Bob professional tennis match "
            "in the 2026 ATP Lyon Round Of 16 after a ball has been played, "
            "then the market resolves to Yes."
        ),
    }


def test_parse_market() -> None:
    market = _parse_market(raw_market("Alice", "A"), tour="atp")
    assert market.player == "Alice"
    assert market.yes_bid == 0.50
    assert market.yes_ask == 0.52
    assert market.mid == 0.51
    assert market.volume == 1000
    assert market.start_time == datetime(2026, 10, 21, 21, 10, tzinfo=timezone.utc)
    assert market.close_time == datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc)
    assert market.settlement_value == 0.25


def test_group_markets() -> None:
    events = _events_from_markets(
        [raw_market("Alice", "A"), raw_market("Bob", "B")],
        tour="atp",
        series_ticker="KXATPMATCH",
    )
    assert len(events) == 1
    assert events[0].players == ("Alice", "Bob")
    assert events[0].tournament == "Lyon"


def test_ignore_extra_markets() -> None:
    events = _events_from_markets(
        [raw_market("Alice", "A"), raw_market("Bob", "B"), raw_market("Carol", "C")],
        tour="atp",
        series_ticker="KXATPMATCH",
    )
    assert events == []


def test_group_three_way_markets() -> None:
    tie = raw_market("Tie", "TIE")
    tie["title"] = "Tie is the result"
    events = _events_from_markets(
        [raw_market("Alice", "A"), raw_market("Bob", "B"), tie],
        tour="epl",
        series_ticker="KXEPLGAME",
        sport="soccer",
        league="epl",
        allow_draw=True,
    )
    assert len(events) == 1
    assert events[0].sport == "soccer"
    assert events[0].draw_outcome == "Tie"
    assert len(events[0].markets) == 3


def test_two_way_rejects_three_way_markets() -> None:
    tie = raw_market("Tie", "TIE")
    events = _events_from_markets(
        [raw_market("Alice", "A"), raw_market("Bob", "B"), tie],
        tour="atp",
        series_ticker="KXATPMATCH",
    )
    assert events == []
