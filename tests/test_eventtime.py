from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.eventtime import DEFAULT_DURATIONS_HOURS, resolve_event_start
from paperlab.kalshi import _events_from_markets
from paperlab.schedules import _parse_espn_time

DURATIONS = {"tennis": 2.5, "nba": 2.75, "soccer": 2.4, "ufc": 0.8}


def _market(occurrence: str, close_time: str) -> dict:
    return {
        "ticker": "A",
        "event_ticker": "EVENT",
        "series_ticker": "KXATPMATCH",
        "title": "Alice wins",
        "yes_sub_title": "Alice",
        "yes_bid_dollars": "0.50",
        "yes_ask_dollars": "0.52",
        "no_bid_dollars": "0.48",
        "no_ask_dollars": "0.50",
        "last_price_dollars": "0.51",
        "volume_fp": "1000",
        "open_interest_fp": "500",
        "status": "active",
        "result": "",
        "occurrence_datetime": occurrence,
        "close_time": close_time,
        "rules_primary": "",
    }


def test_resolved_start_uses_close_time_when_market_has_settled() -> None:
    occurrence = datetime(2026, 10, 24, 5, 0, tzinfo=timezone.utc)
    close = datetime(2026, 10, 24, 4, 33, tzinfo=timezone.utc)
    start, source = resolve_event_start(occurrence, close, "nba", DURATIONS)
    assert source == "close_time"
    assert start == close - timedelta(hours=2.75)


def test_resolved_start_ignores_far_future_close_deadline() -> None:
    """An open market's close_time is a settlement deadline days away."""
    occurrence = datetime(2026, 11, 2, 5, 0, tzinfo=timezone.utc)
    close = datetime(2026, 11, 4, 2, 0, tzinfo=timezone.utc)
    start, source = resolve_event_start(occurrence, close, "nba", DURATIONS)
    assert source == "occurrence"
    assert start == occurrence - timedelta(hours=2.75)


def test_resolved_start_never_uses_occurrence_as_kickoff() -> None:
    occurrence = datetime(2026, 10, 24, 5, 0, tzinfo=timezone.utc)
    start, _ = resolve_event_start(occurrence, None, "soccer", DURATIONS)
    assert start is not None and start < occurrence


def test_event_start_is_before_market_close_and_occurrence() -> None:
    occurrence = "2026-10-24T05:00:00Z"
    close = "2026-10-24T04:33:00Z"
    events = _events_from_markets(
        [
            _market(occurrence, close),
            {**_market(occurrence, close), "ticker": "B", "yes_sub_title": "Bob"},
        ],
        tour="atp",
        series_ticker="KXATPMATCH",
        sport="nba",
        durations=DURATIONS,
    )
    assert len(events) == 1
    event = events[0]
    assert event.start_time is not None
    assert event.start_time < datetime(2026, 10, 24, 4, 33, tzinfo=timezone.utc)
    assert event.start_source == "close_time"
    assert event.occurrence_time == datetime(2026, 10, 24, 5, 0, tzinfo=timezone.utc)


def test_espn_time_is_parsed_as_utc() -> None:
    assert _parse_espn_time("2026-10-24T02:00Z") == datetime(
        2026, 10, 24, 2, 0, tzinfo=timezone.utc
    )
    assert _parse_espn_time("") is None
