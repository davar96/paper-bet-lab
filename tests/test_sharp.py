from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from paperlab.sharp import (
    API_KEY_ENV,
    BASE_URL,
    LEAGUE_SPORT_KEYS,
    ODDS_PATH,
    SCORES_PATH,
    SharpError,
    fetch_pinnacle_h2h,
    fetch_scores,
    league_for_sport_key,
    normalize_sport_keys,
    parse_odds_payload,
    sport_key_for,
)

CAPTURED = datetime(2026, 10, 29, 10, 5, tzinfo=timezone.utc)
DUMMY_KEY = "dummy-key-do-not-print"


def h2h(*outcomes: tuple[str, float]) -> dict:
    return {
        "key": "h2h",
        "outcomes": [{"name": name, "price": price} for name, price in outcomes],
    }


def event(
    event_id: str = "abc123",
    home: str = "Arsenal",
    away: str = "Chelsea",
    bookmakers: list[dict] | None = None,
    sport_key: str = "soccer_epl",
) -> dict:
    if bookmakers is None:
        bookmakers = [
            {
                "key": "bet365",
                "markets": [h2h(("Arsenal", 2.10), ("Draw", 3.50), ("Chelsea", 3.80))],
            },
            {
                "key": "pinnacle",
                "markets": [h2h(("Arsenal", 2.05), ("Draw", 3.60), ("Chelsea", 3.90))],
            },
        ]
    return {
        "id": event_id,
        "sport_key": sport_key,
        "commence_time": "2026-10-31T15:00:00Z",
        "home_team": home,
        "away_team": away,
        "bookmakers": bookmakers,
    }


def test_endpoint_is_the_verified_odds_api_url() -> None:
    assert (
        BASE_URL + ODDS_PATH.format(sport="soccer_epl")
        == "https://api.the-odds-api.com/v4/sports/soccer_epl/odds"
    )


def test_parse_odds_payload_reads_pinnacle_only() -> None:
    events = parse_odds_payload([event()], captured_at=CAPTURED)

    assert len(events) == 1
    sharp = events[0]
    assert sharp.event_id == "abc123"
    assert sharp.sport_key == "soccer_epl"
    assert sharp.league == "epl"
    assert sharp.home == "Arsenal"
    assert sharp.away == "Chelsea"
    assert sharp.commence_time == datetime(2026, 10, 31, 15, 0, tzinfo=timezone.utc)
    assert sharp.outcome_prices() == {"home": 2.05, "draw": 3.60, "away": 3.90}
    assert sharp.captured_at == CAPTURED
    assert sharp.raw is not None
    books = [bookmaker["key"] for bookmaker in sharp.raw["bookmakers"]]
    assert books == ["pinnacle"]


def test_parse_odds_payload_requires_complete_line() -> None:
    no_pinnacle = [
        {"key": "bet365", "markets": [h2h(("Arsenal", 2.10), ("Chelsea", 3.80))]}
    ]
    partial = [{"key": "pinnacle", "markets": [h2h(("Arsenal", 2.05))]}]
    events = parse_odds_payload(
        [event(bookmakers=no_pinnacle), event(event_id="x", bookmakers=partial)],
        captured_at=CAPTURED,
    )
    assert events == []


def test_parse_odds_payload_accepts_wrapped_data() -> None:
    events = parse_odds_payload({"data": [event()]}, captured_at=CAPTURED)
    assert [sharp.event_id for sharp in events] == ["abc123"]
    assert parse_odds_payload(None) == []
    assert parse_odds_payload([{"id": "poor"}]) == []


def test_parse_odds_payload_matches_team_names_case_insensitively() -> None:
    bookmakers = [
        {
            "key": "pinnacle",
            "markets": [h2h(("arsenal", 2.05), ("DRAW", 3.60), ("chelsea", 3.90))],
        }
    ]
    events = parse_odds_payload([event(bookmakers=bookmakers)], captured_at=CAPTURED)
    assert events[0].odds_home == 2.05
    assert events[0].odds_draw == 3.60


def test_sport_key_maps_cover_project_leagues() -> None:
    for league, key in LEAGUE_SPORT_KEYS.items():
        assert sport_key_for(league) == key
        assert league_for_sport_key(key) == league
    assert sport_key_for("epl") == "soccer_epl"
    assert sport_key_for("nope") is None
    assert league_for_sport_key("soccer_unknown") is None


def test_normalize_sport_keys_accepts_both_vocabularies() -> None:
    assert normalize_sport_keys("epl") == ["soccer_epl"]
    assert normalize_sport_keys(["soccer_epl", "laliga", "epl"]) == [
        "soccer_epl",
        "soccer_spain_la_liga",
    ]
    assert normalize_sport_keys(None) == list(LEAGUE_SPORT_KEYS.values())
    assert normalize_sport_keys([]) == []
    with pytest.raises(ValueError, match="unknown league"):
        normalize_sport_keys(["bogus"])


def test_fetch_without_key_warns_and_skips_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(500)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        result = fetch_pinnacle_h2h(["epl"], client=client)

    assert result.events == []
    assert result.requests_remaining is None
    assert result.warning is not None and API_KEY_ENV in result.warning
    assert called == []
    assert API_KEY_ENV in capsys.readouterr().out


def test_fetch_passes_key_in_query_and_reads_remaining(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(API_KEY_ENV, DUMMY_KEY)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json=[event()],
            headers={"x-requests-remaining": "41", "x-requests-used": "9"},
        )

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        result = fetch_pinnacle_h2h(["epl"], client=client)

    assert len(requests) == 1
    request = requests[0]
    assert request.url.path == "/v4/sports/soccer_epl/odds"
    assert "sport" not in request.url.params
    assert request.url.params["regions"] == "eu"
    assert request.url.params["markets"] == "h2h"
    assert request.url.params["oddsFormat"] == "decimal"
    assert request.url.params["apiKey"] == DUMMY_KEY

    assert result.requests_remaining == 41
    assert result.sport_keys == ("soccer_epl",)
    assert [sharp.event_id for sharp in result.events] == ["abc123"]
    assert result.warning is None

    captured = capsys.readouterr()
    assert DUMMY_KEY not in captured.out
    assert DUMMY_KEY not in captured.err
    assert DUMMY_KEY not in repr(result)


def test_fetch_keeps_minimum_remaining_across_leagues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(API_KEY_ENV, DUMMY_KEY)
    remaining = iter(["40", "39"])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=[event()], headers={"x-requests-remaining": next(remaining)}
        )

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        result = fetch_pinnacle_h2h(["epl", "laliga"], client=client)

    assert result.requests_remaining == 39
    assert len(result.events) == 2


def test_fetch_error_does_not_leak_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(API_KEY_ENV, DUMMY_KEY)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, headers={"x-requests-remaining": "0"})

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(SharpError) as caught:
            fetch_pinnacle_h2h(["epl"], client=client)

    message = str(caught.value)
    assert "401" in message
    assert "soccer_epl" in message
    assert DUMMY_KEY not in message


def score_event(
    event_id: str = "abc123",
    *,
    completed: bool = True,
    home: str = "Arsenal",
    away: str = "Chelsea",
    scores: list[dict] | None = None,
) -> dict:
    if scores is None:
        scores = [
            {"name": home, "score": "2"},
            {"name": away, "score": "1"},
        ]
    return {
        "id": event_id,
        "sport_key": "soccer_epl",
        "commence_time": "2026-10-31T15:00:00Z",
        "completed": completed,
        "home_team": home,
        "away_team": away,
        "scores": scores,
    }


def test_scores_endpoint_is_the_verified_scores_api_url() -> None:
    assert (
        BASE_URL + SCORES_PATH.format(sport="soccer_epl")
        == "https://api.the-odds-api.com/v4/sports/soccer_epl/scores"
    )


def test_fetch_scores_passes_days_from_and_reads_remaining(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(API_KEY_ENV, DUMMY_KEY)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json=[score_event()],
            headers={"x-requests-remaining": "490"},
        )

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        result = fetch_scores(["epl"], days_from=5, client=client)

    assert len(requests) == 1
    request = requests[0]
    assert request.url.path == "/v4/sports/soccer_epl/scores"
    assert request.url.params["daysFrom"] == "5"
    assert request.url.params["dateFormat"] == "iso"
    assert request.url.params["apiKey"] == DUMMY_KEY

    assert result.requests_remaining == 490
    assert result.requests_used == 1
    assert result.sport_keys == ("soccer_epl",)
    assert result.warning is None
    assert [row["event_id"] for row in result.scores] == ["abc123"]
    assert result.scores[0]["home_score"] == 2
    assert result.scores[0]["away_score"] == 1
    assert result.scores[0]["completed"] is True

    captured = capsys.readouterr()
    assert DUMMY_KEY not in captured.out
    assert DUMMY_KEY not in captured.err
    assert DUMMY_KEY not in repr(result)


def test_fetch_scores_without_key_warns_and_skips_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    called: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return httpx.Response(500)

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        result = fetch_scores(["epl"], client=client)

    assert result.scores == []
    assert result.requests_remaining is None
    assert result.warning is not None and API_KEY_ENV in result.warning
    assert called == []
    assert API_KEY_ENV in capsys.readouterr().out


def test_fetch_scores_error_does_not_leak_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(API_KEY_ENV, DUMMY_KEY)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, headers={"x-requests-remaining": "0"})

    with httpx.Client(
        base_url=BASE_URL, transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(SharpError) as caught:
            fetch_scores(["epl"], client=client)

    message = str(caught.value)
    assert "401" in message
    assert "soccer_epl" in message
    assert DUMMY_KEY not in message
