from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from paperlab import unibet
from paperlab.unibet import (
    BASE_URL,
    LIST_VIEW_PATH,
    UnibetError,
    fetch_football_offers,
    parse_list_view,
)

CAPTURED = datetime(2026, 10, 29, 10, 5, tzinfo=timezone.utc)


def outcome(label: str, odds: int, status: str = "OPEN") -> dict:
    return {"id": 1, "label": label, "odds": odds, "status": status}


def offer(
    home: int = 1560,
    draw: int = 3400,
    away: int = 4200,
    statuses: dict[str, str] | None = None,
    offer_type: str = "Match",
    criterion: str = "Full Time",
) -> dict:
    statuses = statuses or {}
    return {
        "id": 55,
        "betOfferType": {"id": 2, "name": offer_type, "englishName": offer_type},
        "criterion": {"id": 1, "label": criterion, "englishName": criterion},
        "outcomes": [
            outcome("1", home, statuses.get("1", "OPEN")),
            outcome("X", draw, statuses.get("X", "OPEN")),
            outcome("2", away, statuses.get("2", "OPEN")),
        ],
    }


def entry(
    event_id: int = 1001,
    home: str = "Arsenal",
    away: str = "Chelsea",
    start: str | None = "2026-10-30T19:00:00Z",
    group: str | None = "Premier League",
    offers: list[dict] | None = None,
) -> dict:
    event = {
        "id": event_id,
        "englishName": f"{home} - {away}",
        "homeName": home,
        "awayName": away,
        "start": start,
        "group": group,
        "groupId": 100,
    }
    return {"event": event, "betOffers": offers if offers is not None else [offer()]}


def payload(*entries: dict) -> dict:
    return {"events": list(entries), "range": {"from": 0, "to": 100}}


def test_endpoint_is_the_verified_kambi_url() -> None:
    assert BASE_URL + LIST_VIEW_PATH == (
        "https://eu-offering-api.kambicdn.com/offering/v2018/ubbe"
        "/listView/football"
    )


def test_parse_list_view_reads_full_time_1x2() -> None:
    events = parse_list_view(payload(entry()), captured_at=CAPTURED)

    assert len(events) == 1
    event = events[0]
    assert event.event_id == "1001"
    assert event.home == "Arsenal"
    assert event.away == "Chelsea"
    assert event.start == datetime(2026, 10, 30, 19, 0, tzinfo=timezone.utc)
    assert event.league == "Premier League"
    assert (event.odds_1, event.odds_x, event.odds_2) == (1.56, 3.40, 4.20)
    assert event.captured_at == CAPTURED
    assert event.outcome_prices() == {"home": 1.56, "draw": 3.40, "away": 4.20}


def test_parse_list_view_prefers_full_time_match_over_other_markets() -> None:
    half_time = offer(home=2100, draw=2200, away=3100, criterion="Half Time")
    draw_no_bet = offer(home=1300, draw=5000, away=2600, offer_type="Draw No Bet")
    events = parse_list_view(
        payload(entry(offers=[half_time, draw_no_bet, offer()])), captured_at=CAPTURED
    )

    assert (events[0].odds_1, events[0].odds_x, events[0].odds_2) == (1.56, 3.40, 4.20)


def test_parse_list_view_treats_suspended_outcome_as_missing() -> None:
    suspended = offer(statuses={"X": "SUSPENDED"})
    events = parse_list_view(payload(entry(offers=[suspended])), captured_at=CAPTURED)

    assert events[0].odds_x is None
    assert events[0].outcome_prices() == {"home": 1.56, "away": 4.20}


def test_parse_list_view_tolerates_missing_market_fields() -> None:
    no_market = {"event": {"id": 7, "homeName": "A", "awayName": "B"}}
    malformed = {"event": {"id": 8, "homeName": "C", "awayName": "D"}, "betOffers": "x"}
    no_home = entry(event_id=9, home="")
    events = parse_list_view(
        payload(entry(), no_market, malformed, no_home), captured_at=CAPTURED
    )

    assert [event.event_id for event in events] == ["1001", "7", "8"]
    assert events[1].start is None
    assert events[1].league is None
    assert events[1].odds_1 is None
    assert events[2].outcome_prices() == {}


def test_parse_list_view_handles_junk_payloads() -> None:
    assert parse_list_view(None) == []
    assert parse_list_view({"events": None}) == []
    assert parse_list_view({"events": ["not-an-event"]}) == []
    assert parse_list_view("payload") == []  # type: ignore[arg-type]


def test_parse_list_view_deduplicates_events() -> None:
    events = parse_list_view(payload(entry(), entry()), captured_at=CAPTURED)
    assert len(events) == 1


def test_parse_list_view_does_not_repr_the_raw_offer() -> None:
    events = parse_list_view(payload(entry()), captured_at=CAPTURED)
    assert events[0].raw is not None
    assert "betOfferType" not in repr(events[0])


class _Clock:
    """Stand-in for the ``time`` module so the retry does not actually sleep."""

    @staticmethod
    def sleep(_: float) -> None:
        return None


def test_fetch_retries_once_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json=payload(entry()))

    monkeypatch.setattr(unibet, "time", _Clock)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        events = fetch_football_offers(client=client)

    assert len(calls) == 2
    assert calls[0].url.path.endswith(LIST_VIEW_PATH)
    assert calls[0].url.params["lang"] == "en_GB"
    assert calls[0].url.params["market"] == "BE"
    assert calls[0].url.params["useCombined"] == "true"
    assert [event.event_id for event in events] == ["1001"]


def test_fetch_raises_after_persistent_429() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(429)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(UnibetError, match="429"):
            fetch_football_offers(client=client)
    assert len(calls) == 2


def test_fetch_raises_on_other_http_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(UnibetError, match="503"):
            fetch_football_offers(client=client)
