from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import AppContext
from .eventtime import resolve_event_start


class KalshiError(RuntimeError):
    pass


def _utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_float(*values: Any) -> float | None:
    for value in values:
        parsed = _float(value)
        if parsed is not None:
            return parsed
    return None


@dataclass(frozen=True)
class Market:
    ticker: str
    event_ticker: str
    series_ticker: str
    player: str
    yes_bid: float | None
    yes_ask: float | None
    no_bid: float | None
    no_ask: float | None
    last_price: float | None
    volume: float
    open_interest: float
    status: str
    result: str
    start_time: datetime | None
    rules_primary: str
    raw: dict[str, Any] = field(repr=False)
    close_time: datetime | None = None
    settlement_value: float | None = None
    occurrence_time: datetime | None = None

    @property
    def mid(self) -> float | None:
        if self.yes_bid is None or self.yes_ask is None:
            return None
        return (self.yes_bid + self.yes_ask) / 2.0

    @property
    def spread(self) -> float | None:
        if self.yes_bid is None or self.yes_ask is None:
            return None
        return self.yes_ask - self.yes_bid


@dataclass(frozen=True)
class Event:
    event_ticker: str
    series_ticker: str
    tour: str
    title: str
    tournament: str | None
    start_time: datetime | None
    markets: tuple[Market, ...]
    sport: str = "tennis"
    league: str | None = None
    home_team: str | None = None
    away_team: str | None = None
    occurrence_time: datetime | None = None
    start_source: str | None = None

    @property
    def players(self) -> tuple[str, str]:
        return (self.markets[0].player, self.markets[1].player)

    @property
    def outcomes(self) -> tuple[str, ...]:
        return tuple(market.player for market in self.markets)

    @property
    def draw_outcome(self) -> str | None:
        for market in self.markets:
            label = market.player.strip().lower()
            if label in {"tie", "draw"}:
                return market.player
        return None


_TOURNAMENT_RE = re.compile(
    r"in the \d{4}\s+(ATP|WTA)\s+(.+?)\s+Round",
    re.IGNORECASE,
)


def _parse_market(raw: dict[str, Any], tour: str) -> Market:
    yes_bid = _first_float(raw.get("yes_bid_dollars"), raw.get("yes_bid"))
    yes_ask = _first_float(raw.get("yes_ask_dollars"), raw.get("yes_ask"))
    no_bid = _first_float(raw.get("no_bid_dollars"), raw.get("no_bid"))
    no_ask = _first_float(raw.get("no_ask_dollars"), raw.get("no_ask"))
    last_price = _first_float(
        raw.get("last_price_dollars"),
        raw.get("last_price"),
    )
    if yes_bid is not None and yes_bid > 1.0:
        yes_bid /= 100.0
    if yes_ask is not None and yes_ask > 1.0:
        yes_ask /= 100.0
    if no_bid is not None and no_bid > 1.0:
        no_bid /= 100.0
    if no_ask is not None and no_ask > 1.0:
        no_ask /= 100.0
    if last_price is not None and last_price > 1.0:
        last_price /= 100.0

    player = str(raw.get("yes_sub_title") or "").strip()
    if not player:
        title = str(raw.get("title") or "")
        player = title.replace(" wins", "").strip()

    # Kalshi's occurrence timestamp is post-event for sports markets; it is kept
    # as `occurrence_time` and must never be treated as a start time.
    occurrence = _utc(
        raw.get("occurrence_datetime")
        or raw.get("expected_expiration_time")
        or raw.get("close_time")
    )
    return Market(
        ticker=str(raw.get("ticker") or ""),
        event_ticker=str(raw.get("event_ticker") or ""),
        series_ticker=str(raw.get("series_ticker") or ""),
        player=player,
        yes_bid=yes_bid,
        yes_ask=yes_ask,
        no_bid=no_bid,
        no_ask=no_ask,
        last_price=last_price,
        volume=_float(raw.get("volume_fp")) or _float(raw.get("volume")) or 0.0,
        open_interest=_float(raw.get("open_interest_fp"))
        or _float(raw.get("open_interest"))
        or 0.0,
        status=str(raw.get("status") or ""),
        result=str(raw.get("result") or "").lower(),
        start_time=occurrence,
        occurrence_time=occurrence,
        rules_primary=str(raw.get("rules_primary") or ""),
        raw=raw,
        close_time=_utc(raw.get("close_time")),
        settlement_value=_first_float(raw.get("settlement_value_dollars")),
    )


def _parse_tournament(rules: str) -> str | None:
    match = _TOURNAMENT_RE.search(rules)
    if match:
        return match.group(2).strip()
    return None


class KalshiClient:
    def __init__(self, ctx: AppContext, timeout: float = 25.0) -> None:
        self._base_url = ctx.config.data.kalshi_base_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self._base_url,
            timeout=timeout,
            headers={
                "User-Agent": "paper-bet-lab/0.1",
                "Accept": "application/json",
            },
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "KalshiClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
        reraise=True,
    )
    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._client.get(path, params=params)
        if response.status_code >= 400:
            raise KalshiError(
                f"Kalshi GET {path} failed with {response.status_code}: "
                f"{response.text[:500]}"
            )
        return response.json()

    def get_markets(
        self,
        series_ticker: str,
        status: str = "open",
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        markets: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            params: dict[str, Any] = {
                "series_ticker": series_ticker,
                "status": status,
                "limit": limit,
            }
            if cursor:
                params["cursor"] = cursor
            payload = self._get("/markets", params=params)
            batch = payload.get("markets") or []
            markets.extend(batch)
            cursor = payload.get("cursor")
            if not cursor or not batch or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
            time.sleep(0.15)
        return markets

    def get_market(self, ticker: str) -> Market:
        payload = self._get(f"/markets/{ticker}")
        raw = payload.get("market") or {}
        return _parse_market(raw, tour="")

    def get_event(self, event_ticker: str) -> dict[str, Any]:
        return self._get(f"/events/{event_ticker}")


def _events_from_markets(
    raw_markets: Iterable[dict[str, Any]],
    tour: str,
    series_ticker: str,
    sport: str = "tennis",
    league: str | None = None,
    allow_draw: bool = False,
    durations: dict[str, float] | None = None,
) -> list[Event]:
    grouped: dict[str, list[Market]] = {}
    for raw in raw_markets:
        market = _parse_market(raw, tour=tour)
        if not market.ticker or not market.event_ticker:
            continue
        if market.status.lower() not in {"active", "open"}:
            continue
        if market.result:
            continue
        grouped.setdefault(market.event_ticker, []).append(market)

    events: list[Event] = []
    for event_ticker, markets in grouped.items():
        expected = 3 if allow_draw else 2
        if len(markets) != expected:
            continue
        players = {market.player for market in markets}
        if len(players) != expected or any(not player for player in players):
            continue
        if allow_draw and not any(
            market.player.strip().lower() in {"tie", "draw"}
            for market in markets
        ):
            continue
        occurrences = [
            market.occurrence_time or market.start_time
            for market in markets
            if market.occurrence_time or market.start_time
        ]
        occurrence = min(occurrences) if occurrences else None
        closes = [market.close_time for market in markets if market.close_time]
        close_time = max(closes) if closes else None
        start_time, start_source = resolve_event_start(
            occurrence, close_time, sport, durations
        )
        tournament = _parse_tournament(markets[0].rules_primary)
        ordered = tuple(sorted(markets, key=lambda item: item.player.lower()))
        events.append(
            Event(
                event_ticker=event_ticker,
                series_ticker=series_ticker,
                tour=tour,
                title=" vs ".join(market.player for market in ordered),
                tournament=tournament,
                start_time=start_time,
                markets=ordered,
                sport=sport,
                league=league or tour,
                occurrence_time=occurrence,
                start_source=start_source,
            )
        )
    return events


def fetch_upcoming_events(
    ctx: AppContext,
    now: datetime | None = None,
    client: KalshiClient | None = None,
) -> tuple[list[Event], list[str]]:
    now = now or datetime.now(timezone.utc)
    horizon = now + timedelta(hours=ctx.config.strategy.lookahead_hours)
    own_client = client is None
    client = client or KalshiClient(ctx)
    events: list[Event] = []
    warnings: list[str] = []
    sports = ctx.config.sports or {
        "tennis": type(
            "TennisSport",
            (),
            {
                "series": ctx.config.tennis.series,
                "draw_market": False,
            },
        )()
    }
    try:
        for sport, sport_config in sports.items():
            if not sport_config.series:
                warnings.append(f"No Kalshi series configured for {sport}")
                continue
            for league, series in sport_config.series.items():
                try:
                    raw_markets = client.get_markets(series, status="open")
                except Exception as error:  # noqa: BLE001 - surfaced to caller
                    warnings.append(f"{series}: {error}")
                    continue
                parsed = _events_from_markets(
                    raw_markets,
                    tour=league,
                    series_ticker=series,
                    sport=sport,
                    league=league,
                    allow_draw=sport_config.draw_market,
                    durations=ctx.config.event_time.durations_hours,
                )
                for event in parsed:
                    if event.start_time is None:
                        continue
                    if now <= event.start_time <= horizon:
                        events.append(event)
    finally:
        if own_client:
            client.close()
    events.sort(key=lambda event: event.start_time or now)
    return events, warnings
