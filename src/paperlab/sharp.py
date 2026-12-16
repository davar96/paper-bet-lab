"""Sharp 1X2 benchmark from The Odds API v4 (Pinnacle).

Pinnacle's price is the measurement line for the football harness: it is the
book whose closing 1X2 the backtest already uses as the "sharp close". This
module pulls the same book's live prices so a captured soft price can be
compared with the sharp market at the same moment, instead of comparing two
snapshots that were taken hours apart.

The API key is read from ``THE_ODDS_API_KEY`` at call time, placed only in the
outbound query string, and never printed, logged, returned or written to disk.
When the variable is missing, :func:`fetch_pinnacle_h2h` returns an empty
:class:`SharpResult` carrying a warning instead of raising, so an unattended
poll keeps running.

Quota note: an ``/odds`` call costs ``markets × regions`` credits, so ``h2h`` in
one region is 1 credit and ``h2h,totals`` is 2; ``/sports`` costs nothing and
is how a new league key is discovered, and ``/scores`` costs 2. The
``x-requests-remaining`` header is surfaced on :class:`SharpResult`,
:class:`QuoteResult` and :class:`ScoreResult` and should be watched by callers.

:func:`parse_quotes` flattens every bookmaker, market and priced outcome for the
value-betting join. :func:`parse_odds_payload` keeps its Pinnacle-only 1X2
contract unchanged. :func:`fetch_scores` reads completed results, joined to the
odds payload by the API event id.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

import httpx
import pandas as pd

BASE_URL = "https://api.the-odds-api.com/v4"
ODDS_PATH = "/sports/{sport}/odds"
SCORES_PATH = "/sports/{sport}/scores"
SPORTS_PATH = "/sports"
API_KEY_ENV = "THE_ODDS_API_KEY"
BOOK = "pinnacle"
SOURCE = "sharp"
REGIONS = "eu"
MARKETS = "h2h"
#: Credits charged for one ``/scores`` call, independent of the sport list.
SCORES_CREDITS = 2
USER_AGENT = "paper-bet-lab/0.1"

# Project league key -> The Odds API sport key.
LEAGUE_SPORT_KEYS = {
    "epl": "soccer_epl",
    "laliga": "soccer_spain_la_liga",
    "bundesliga": "soccer_germany_bundesliga",
    "seriea": "soccer_italy_serie_a",
    "ligue1": "soccer_france_ligue_one",
}
SPORT_KEY_LEAGUES = {
    sport_key: league for league, sport_key in LEAGUE_SPORT_KEYS.items()
}

_H2H_ALIASES = frozenset({"h2h", "moneyline", "head to head"})

#: Long quote frame: one row per bookmaker, market and priced outcome.
QUOTE_COLUMNS = [
    "event_id",
    "sport_key",
    "league",
    "home",
    "away",
    "commence_time",
    "bookmaker",
    "market_key",
    "line",
    "selection",
    "price",
    "captured_at",
]


class SharpError(RuntimeError):
    """Raised when The Odds API cannot be read."""


@dataclass(frozen=True)
class SharpEvent:
    """One match with Pinnacle's decimal 1X2 prices at capture time."""

    event_id: str
    league: str | None
    sport_key: str
    home: str
    away: str
    commence_time: datetime | None
    odds_home: float
    odds_draw: float
    odds_away: float
    captured_at: datetime
    raw: dict[str, Any] | None = field(default=None, repr=False, compare=False)

    def outcome_prices(self) -> dict[str, float]:
        return {
            "home": self.odds_home,
            "draw": self.odds_draw,
            "away": self.odds_away,
        }


@dataclass(frozen=True)
class SharpResult:
    """Events plus the quota signal from the last request."""

    events: list[SharpEvent] = field(default_factory=list)
    requests_remaining: int | None = None
    sport_keys: tuple[str, ...] = ()
    warning: str | None = None


@dataclass(frozen=True)
class QuoteResult:
    """Every bookmaker's quotes plus the quota signal for the whole capture."""

    quotes: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame(columns=QUOTE_COLUMNS)
    )
    requests_remaining: int | None = None
    requests_used: int = 0
    sport_keys: tuple[str, ...] = ()
    warning: str | None = None


@dataclass(frozen=True)
class ScoreResult:
    """Completed results plus the quota signal for the whole capture."""

    scores: list[dict[str, Any]] = field(default_factory=list)
    requests_remaining: int | None = None
    requests_used: int = 0
    sport_keys: tuple[str, ...] = ()
    warning: str | None = None


def sport_key_for(league: str) -> str | None:
    return LEAGUE_SPORT_KEYS.get(str(league).strip().lower())


def league_for_sport_key(sport_key: str) -> str | None:
    return SPORT_KEY_LEAGUES.get(str(sport_key).strip().lower())


def normalize_sport_keys(values: Sequence[str] | str | None) -> list[str]:
    """Accept project league keys or Odds API keys, keeping first-seen order.

    ``None`` means every mapped league. An unrecognised value raises
    :class:`ValueError` rather than silently dropping the league.
    """
    if values is None:
        return list(LEAGUE_SPORT_KEYS.values())
    if isinstance(values, str):
        values = [values]
    keys: list[str] = []
    for value in values:
        token = str(value).strip().lower()
        if not token:
            continue
        if token in SPORT_KEY_LEAGUES:
            mapped = token
        elif token in LEAGUE_SPORT_KEYS:
            mapped = LEAGUE_SPORT_KEYS[token]
        else:
            raise ValueError(f"unknown league or sport key {value!r}")
        if mapped not in keys:
            keys.append(mapped)
    return keys


def _utc(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _price(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if price > 1.0 else None


def _line(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    return number if math.isfinite(number) else math.nan


def _score_value(value: Any) -> int | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if math.isfinite(number) else None


def _slug(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _int_header(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _find_bookmaker(bookmakers: Any, key: str) -> Mapping[str, Any] | None:
    if not isinstance(bookmakers, (list, tuple)):
        return None
    for bookmaker in bookmakers:
        if not isinstance(bookmaker, Mapping):
            continue
        if _slug(bookmaker.get("key")) == key:
            return bookmaker
    return None


def _h2h_market(
    bookmaker: Mapping[str, Any], home: str, away: str
) -> tuple[Mapping[str, Any], tuple[float, float, float]] | None:
    """The first complete h2h market and its home/draw/away prices."""
    home_key, away_key = _slug(home), _slug(away)
    markets = bookmaker.get("markets")
    if not isinstance(markets, (list, tuple)):
        return None
    for market in markets:
        if not isinstance(market, Mapping):
            continue
        if _slug(market.get("key")) not in _H2H_ALIASES:
            continue
        home_price = draw_price = away_price = None
        outcomes = market.get("outcomes")
        if not isinstance(outcomes, (list, tuple)):
            continue
        for outcome in outcomes:
            if not isinstance(outcome, Mapping):
                continue
            name = _slug(outcome.get("name"))
            price = _price(outcome.get("price"))
            if price is None:
                continue
            if name == home_key:
                home_price = price
            elif name == away_key:
                away_price = price
            elif name in {"draw", "tie"} and draw_price is None:
                draw_price = price
        if home_price is not None and draw_price is not None and away_price is not None:
            return market, (home_price, draw_price, away_price)
    return None


def _raw_event(
    entry: Mapping[str, Any], sport_key: str, market: Mapping[str, Any]
) -> dict[str, Any]:
    """Provenance without the soft books' copy of the same market."""
    return {
        "id": entry.get("id"),
        "sport_key": sport_key or entry.get("sport_key"),
        "commence_time": entry.get("commence_time"),
        "home_team": entry.get("home_team"),
        "away_team": entry.get("away_team"),
        "bookmakers": [{"key": BOOK, "markets": [dict(market)]}],
    }


def parse_odds_payload(
    payload: Any,
    *,
    sport_key: str | None = None,
    captured_at: datetime | None = None,
) -> list[SharpEvent]:
    """Events with a complete Pinnacle 1X2 line.

    Accepts either the bare v4 array or an object wrapping it under ``data``.
    Events without a Pinnacle bookmaker or without all three prices are
    skipped: a partial line cannot be de-vigged into a benchmark.
    """
    if isinstance(payload, Mapping):
        entries = payload.get("data") or payload.get("events") or []
    elif isinstance(payload, (list, tuple)):
        entries = payload
    else:
        entries = []
    at = _utc(captured_at) or datetime.now(timezone.utc)
    events: list[SharpEvent] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        event_id = entry.get("id")
        home = str(entry.get("home_team") or "").strip()
        away = str(entry.get("away_team") or "").strip()
        if not event_id or not home or not away:
            continue
        key = str(sport_key or entry.get("sport_key") or "")
        bookmaker = _find_bookmaker(entry.get("bookmakers"), BOOK)
        if bookmaker is None:
            continue
        found = _h2h_market(bookmaker, home, away)
        if found is None:
            continue
        market, prices = found
        events.append(
            SharpEvent(
                event_id=str(event_id),
                league=league_for_sport_key(key),
                sport_key=key,
                home=home,
                away=away,
                commence_time=_utc(entry.get("commence_time")),
                odds_home=prices[0],
                odds_draw=prices[1],
                odds_away=prices[2],
                captured_at=at,
                raw=_raw_event(entry, key, market),
            )
        )
    return events


def parse_quotes(
    payload: Any,
    sport_key: str | None = None,
    captured_at: datetime | None = None,
) -> pd.DataFrame:
    """Every bookmaker, market and priced outcome in one long frame.

    Names are kept exactly as the API returns them, because the soft-book join
    happens later. ``totals`` outcomes carry their ``point`` as ``line``; h2h
    rows leave it NaN. Outcomes whose price is non-numeric or not above 1.0 are
    dropped: a suspended quote is not a price.
    """
    if isinstance(payload, Mapping):
        entries = payload.get("data") or payload.get("events") or []
    elif isinstance(payload, (list, tuple)):
        entries = payload
    else:
        entries = []
    at = _utc(captured_at) or datetime.now(timezone.utc)
    stamp = at.isoformat(timespec="seconds")
    records: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        event_id = entry.get("id")
        home = str(entry.get("home_team") or "").strip()
        away = str(entry.get("away_team") or "").strip()
        if not event_id or not home or not away:
            continue
        key = str(sport_key or entry.get("sport_key") or "").strip()
        league = (
            league_for_sport_key(key)
            or str(entry.get("sport_title") or "").strip()
            or key
        )
        commence = _utc(entry.get("commence_time"))
        for bookmaker in entry.get("bookmakers") or []:
            if not isinstance(bookmaker, Mapping):
                continue
            book = str(bookmaker.get("key") or "").strip()
            if not book:
                continue
            for market in bookmaker.get("markets") or []:
                if not isinstance(market, Mapping):
                    continue
                market_key = str(market.get("key") or "").strip()
                if not market_key:
                    continue
                for outcome in market.get("outcomes") or []:
                    if not isinstance(outcome, Mapping):
                        continue
                    selection = str(outcome.get("name") or "").strip()
                    price = _price(outcome.get("price"))
                    if not selection or price is None:
                        continue
                    records.append(
                        {
                            "event_id": str(event_id),
                            "sport_key": key,
                            "league": league,
                            "home": home,
                            "away": away,
                            "commence_time": (
                                commence.isoformat(timespec="seconds")
                                if commence is not None
                                else None
                            ),
                            "bookmaker": book,
                            "market_key": market_key,
                            "line": _line(outcome.get("point")),
                            "selection": selection,
                            "price": price,
                            "captured_at": stamp,
                        }
                    )
    frame = pd.DataFrame(records, columns=QUOTE_COLUMNS)
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    frame["line"] = pd.to_numeric(frame["line"], errors="coerce")
    frame.attrs["captured_at"] = stamp
    return frame


def parse_scores(payload: Any, sport_key: str | None = None) -> list[dict[str, Any]]:
    """One flat dict per event from a ``/scores`` payload.

    ``event_id`` is the API ``id``, which is the same value the odds payload
    carries, so it is the join key. ``home_score`` and ``away_score`` are
    ``None`` when the API has not published a score; a completed 0-0 is 0, not
    ``None``.
    """
    if isinstance(payload, Mapping):
        entries = payload.get("data") or payload.get("events") or []
    elif isinstance(payload, (list, tuple)):
        entries = payload
    else:
        entries = []
    scores: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        event_id = entry.get("id")
        home = str(entry.get("home_team") or "").strip()
        away = str(entry.get("away_team") or "").strip()
        if not event_id or not home or not away:
            continue
        by_name: dict[str, int | None] = {}
        for outcome in entry.get("scores") or []:
            if not isinstance(outcome, Mapping):
                continue
            name = _slug(outcome.get("name"))
            if name:
                by_name[name] = _score_value(outcome.get("score"))
        commence = _utc(entry.get("commence_time"))
        key = str(sport_key or entry.get("sport_key") or "").strip()
        scores.append(
            {
                "event_id": str(event_id),
                "sport_key": key,
                "commence_time": (
                    commence.isoformat(timespec="seconds")
                    if commence is not None
                    else None
                ),
                "completed": bool(entry.get("completed")),
                "home": home,
                "away": away,
                "home_score": by_name.get(_slug(home)),
                "away_score": by_name.get(_slug(away)),
            }
        )
    return scores


def normalize_quote_keys(values: Sequence[str] | str | None) -> list[str]:
    """Project league keys or raw Odds API keys, keeping first-seen order.

    Unlike :func:`normalize_sport_keys` an unrecognised token is kept as an API
    sport key rather than rejected, because tennis and lower-division football
    keys are discovered from ``/sports`` and are not in the project map.
    """
    if values is None:
        return list(LEAGUE_SPORT_KEYS.values())
    if isinstance(values, str):
        values = [values]
    keys: list[str] = []
    for value in values:
        token = str(value).strip()
        if not token:
            continue
        mapped = LEAGUE_SPORT_KEYS.get(token.lower(), token)
        if mapped not in keys:
            keys.append(mapped)
    return keys


def _merge_remaining(current: int | None, left: int | None) -> int | None:
    """The minimum quota left across requests; ``None`` when no header came back."""
    if left is None:
        return current
    return left if current is None else min(current, left)


def fetch_sports(
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    """Active and inactive Odds API sport keys. Does not consume quota.

    Missing or empty ``THE_ODDS_API_KEY`` yields an empty list and a printed
    warning, matching :func:`fetch_pinnacle_h2h`.
    """
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        print(f"warning: {API_KEY_ENV} is not set; sport discovery skipped")
        return []
    owned = client is None
    http = client or httpx.Client(
        base_url=BASE_URL,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        try:
            response = http.get(SPORTS_PATH, params={"apiKey": api_key})
        except httpx.HTTPError as error:
            raise SharpError(
                f"the-odds-api sports request failed: {type(error).__name__}"
            ) from error
        if response.status_code != 200:
            remaining = _int_header(response.headers.get("x-requests-remaining"))
            suffix = (
                f" (requests remaining: {remaining})" if remaining is not None else ""
            )
            raise SharpError(
                f"the-odds-api returned HTTP {response.status_code} "
                f"for {SPORTS_PATH}{suffix}"
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise SharpError(
                f"the-odds-api returned invalid JSON for {SPORTS_PATH}"
            ) from error
    finally:
        if owned:
            http.close()
    entries = payload.get("data") if isinstance(payload, Mapping) else payload
    if not isinstance(entries, (list, tuple)):
        return []
    sports: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        key = str(entry.get("key") or "").strip()
        if not key:
            continue
        sports.append(
            {
                "key": key,
                "title": str(entry.get("title") or "").strip(),
                "active": bool(entry.get("active")),
                "has_outrights": bool(entry.get("has_outrights")),
            }
        )
    return sports


def fetch_market_quotes(
    sport_keys: Sequence[str] | str | None = None,
    markets: str = "h2h,totals",
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> QuoteResult:
    """Every bookmaker's quotes for one request per sport key.

    ``markets`` is the comma-separated Odds API market list. Each sport key
    costs one request regardless of how many markets it names. Missing or empty
    ``THE_ODDS_API_KEY`` yields an empty frame with ``warning`` set.
    """
    keys = normalize_quote_keys(sport_keys)
    market_list = ",".join(
        dict.fromkeys(
            part.strip() for part in str(markets).split(",") if part.strip()
        )
    ) or MARKETS
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        warning = f"{API_KEY_ENV} is not set; sharp capture skipped"
        print(f"warning: {warning}")
        return QuoteResult(
            quotes=pd.DataFrame(columns=QUOTE_COLUMNS),
            sport_keys=tuple(keys),
            warning=warning,
        )
    at = datetime.now(timezone.utc)
    owned = client is None
    http = client or httpx.Client(
        base_url=BASE_URL,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    frames: list[pd.DataFrame] = []
    remaining: int | None = None
    used = 0
    try:
        for key in keys:
            payload, left = _get_odds(http, key, api_key, markets=market_list)
            used += 1
            remaining = _merge_remaining(remaining, left)
            frames.append(
                parse_quotes(payload, sport_key=key, captured_at=at)
            )
    finally:
        if owned:
            http.close()
    if frames:
        quotes = pd.concat(frames, ignore_index=True)
    else:
        quotes = pd.DataFrame(columns=QUOTE_COLUMNS)
    quotes.attrs["captured_at"] = at.isoformat(timespec="seconds")
    return QuoteResult(
        quotes=quotes,
        requests_remaining=remaining,
        requests_used=used,
        sport_keys=tuple(keys),
    )


def fetch_scores(
    sport_keys: Sequence[str] | str | None = None,
    days_from: int = 3,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> ScoreResult:
    """Completed results for every requested sport key.

    Each call costs :data:`SCORES_CREDITS` credits whatever the sport count.
    ``days_from`` is the look-back window in days. Missing or empty
    ``THE_ODDS_API_KEY`` yields an empty result with ``warning`` set.
    """
    keys = normalize_quote_keys(sport_keys)
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        warning = f"{API_KEY_ENV} is not set; score fetch skipped"
        print(f"warning: {warning}")
        return ScoreResult(
            scores=[], sport_keys=tuple(keys), warning=warning
        )
    owned = client is None
    http = client or httpx.Client(
        base_url=BASE_URL,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    scores: list[dict[str, Any]] = []
    remaining: int | None = None
    used = 0
    try:
        for key in keys:
            payload, left = _get_scores(http, key, api_key, days_from=days_from)
            used += 1
            remaining = _merge_remaining(remaining, left)
            scores.extend(parse_scores(payload, sport_key=key))
    finally:
        if owned:
            http.close()
    return ScoreResult(
        scores=scores,
        requests_remaining=remaining,
        requests_used=used,
        sport_keys=tuple(keys),
    )


def _get_scores(
    client: httpx.Client,
    sport_key: str,
    api_key: str,
    days_from: int = 3,
) -> tuple[Any, int | None]:
    """One scores request. Errors never echo the URL, which carries the key."""
    params = {
        "daysFrom": int(days_from),
        "dateFormat": "iso",
        "apiKey": api_key,
    }
    path = SCORES_PATH.format(sport=sport_key)
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as error:
        raise SharpError(
            f"the-odds-api scores request failed for {sport_key}: "
            f"{type(error).__name__}"
        ) from error
    remaining = _int_header(response.headers.get("x-requests-remaining"))
    if response.status_code != 200:
        suffix = (
            f" (requests remaining: {remaining})" if remaining is not None else ""
        )
        raise SharpError(
            f"the-odds-api returned HTTP {response.status_code} "
            f"for scores {sport_key}{suffix}"
        )
    try:
        payload = response.json()
    except ValueError as error:
        raise SharpError(
            f"the-odds-api returned invalid JSON for scores {sport_key}"
        ) from error
    return payload, remaining


def _get_odds(
    client: httpx.Client,
    sport_key: str,
    api_key: str,
    markets: str = MARKETS,
) -> tuple[Any, int | None]:
    """One odds request. Errors never echo the URL, which carries the key."""
    params = {
        "regions": REGIONS,
        "markets": markets,
        "oddsFormat": "decimal",
        "apiKey": api_key,
    }
    path = ODDS_PATH.format(sport=sport_key)
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as error:
        raise SharpError(
            f"the-odds-api request failed for {sport_key}: {type(error).__name__}"
        ) from error
    remaining = _int_header(response.headers.get("x-requests-remaining"))
    if response.status_code != 200:
        suffix = (
            f" (requests remaining: {remaining})" if remaining is not None else ""
        )
        raise SharpError(
            f"the-odds-api returned HTTP {response.status_code} "
            f"for {sport_key}{suffix}"
        )
    try:
        payload = response.json()
    except ValueError as error:
        raise SharpError(
            f"the-odds-api returned invalid JSON for {sport_key}"
        ) from error
    return payload, remaining


def fetch_pinnacle_h2h(
    sport_keys: Sequence[str] | str | None = None,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> SharpResult:
    """Pinnacle decimal 1X2 for every requested sport key.

    ``sport_keys`` accepts project league keys (``epl``) or Odds API keys
    (``soccer_epl``); ``None`` means all five mapped leagues and therefore five
    requests. Missing or empty ``THE_ODDS_API_KEY`` yields an empty result with
    ``warning`` set.
    """
    keys = normalize_sport_keys(sport_keys)
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        warning = f"{API_KEY_ENV} is not set; sharp capture skipped"
        print(f"warning: {warning}")
        return SharpResult(
            events=[], requests_remaining=None, sport_keys=tuple(keys), warning=warning
        )
    owned = client is None
    http = client or httpx.Client(
        base_url=BASE_URL,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    events: list[SharpEvent] = []
    remaining: int | None = None
    try:
        for key in keys:
            payload, left = _get_odds(http, key, api_key)
            remaining = _merge_remaining(remaining, left)
            events.extend(
                parse_odds_payload(
                    payload,
                    sport_key=key,
                    captured_at=datetime.now(timezone.utc),
                )
            )
    finally:
        if owned:
            http.close()
    return SharpResult(
        events=events, requests_remaining=remaining, sport_keys=tuple(keys)
    )
