"""Live 1X2 capture from Unibet Belgium's public Kambi API.

Unibet BE (``ubbe``) serves a white-label Kambi feed with no authentication.
One list-view request returns every upcoming football match together with its
``Match`` / ``Full Time`` bet offer, which is the 1X2 market: outcomes are
labelled ``1``, ``X`` and ``2`` and prices arrive in milliodds (``1560`` is
decimal ``1.56``).

Only :func:`fetch_football_offers` touches the network. :func:`parse_list_view`
turns a payload into :class:`UnibetEvent` rows and is what the tests drive, so
the parsing rules stay offline-checkable.

Suspended outcomes carry a non-``OPEN`` status and are recorded as missing
rather than as a stale price: a quote is only usable when all three prices are
live.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

import httpx

BASE_URL = "https://eu-offering-api.kambicdn.com/offering/v2018/ubbe"
LIST_VIEW_PATH = "/listView/football"
BOOK = "unibet"
SOURCE = "unibet"
USER_AGENT = "paper-bet-lab/0.1"
DEFAULT_RETRY_DELAY = 2.0
MAX_RETRY_DELAY = 10.0

# Kambi outcome labels mapped onto the harness outcome names.
SELECTION_TO_OUTCOME = {"1": "home", "X": "draw", "2": "away"}

_FULL_TIME_LABELS = frozenset({"full time", "fulltime", "full-time"})


class UnibetError(RuntimeError):
    """Raised when the Kambi list view cannot be read."""


@dataclass(frozen=True)
class UnibetEvent:
    """One football match and its 1X2 prices at capture time."""

    event_id: str
    home: str
    away: str
    start: datetime | None
    league: str | None
    odds_1: float | None
    odds_x: float | None
    odds_2: float | None
    captured_at: datetime
    raw: dict[str, Any] | None = field(default=None, repr=False, compare=False)

    def outcome_prices(self) -> dict[str, float]:
        """Priced outcomes as ``{'home': ..., 'draw': ..., 'away': ...}``.

        Suspended or absent outcomes are omitted, so an incomplete market may
        return fewer than three entries.
        """
        prices: dict[str, float] = {}
        for label, value in zip(
            ("1", "X", "2"), (self.odds_1, self.odds_x, self.odds_2)
        ):
            if value is not None:
                prices[SELECTION_TO_OUTCOME[label]] = value
        return prices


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


def _milliodds(value: Any) -> float | None:
    """``1560`` -> ``1.56``; anything that cannot be a decimal price -> None."""
    try:
        price = float(value) / 1000.0
    except (TypeError, ValueError):
        return None
    return price if price > 1.0 else None


def _slug(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _is_full_time_1x2(offer: Mapping[str, Any]) -> bool:
    offer_type = offer.get("betOfferType") or {}
    if not isinstance(offer_type, Mapping):
        return False
    name = _slug(offer_type.get("englishName") or offer_type.get("name"))
    if name != "match":
        return False
    criterion = offer.get("criterion") or {}
    if not isinstance(criterion, Mapping):
        return False
    label = _slug(criterion.get("englishName") or criterion.get("label"))
    return label in _FULL_TIME_LABELS


def _match_offer(offers: Any) -> Mapping[str, Any] | None:
    """The first ``Match`` / ``Full Time`` offer, or None when there is none."""
    if not isinstance(offers, (list, tuple)):
        return None
    for offer in offers:
        if isinstance(offer, Mapping) and _is_full_time_1x2(offer):
            return offer
    return None


def _outcome_prices(offer: Mapping[str, Any] | None) -> dict[str, float | None]:
    """Open 1X2 prices keyed by Kambi label; non-OPEN outcomes stay None."""
    prices: dict[str, float | None] = {"1": None, "X": None, "2": None}
    if offer is None:
        return prices
    outcomes = offer.get("outcomes")
    if not isinstance(outcomes, (list, tuple)):
        return prices
    for outcome in outcomes:
        if not isinstance(outcome, Mapping):
            continue
        label = str(outcome.get("label") or "").strip().upper()
        if label not in SELECTION_TO_OUTCOME:
            continue
        status = str(outcome.get("status") or "OPEN").strip().upper()
        if status != "OPEN":
            continue
        price = _milliodds(outcome.get("odds"))
        if price is not None:
            prices[label] = price
    return prices


def parse_list_view(
    payload: Mapping[str, Any] | None,
    captured_at: datetime | None = None,
) -> list[UnibetEvent]:
    """Turn a Kambi ``listView/football`` payload into events.

    Events missing an id, a home name or an away name are skipped; everything
    else is kept even when the 1X2 market or some of its outcomes are missing,
    because a partially quoted match is still evidence about the book's
    coverage. Duplicate event ids keep their first appearance.
    """
    at = _utc(captured_at) or datetime.now(timezone.utc)
    if not isinstance(payload, Mapping):
        return []
    entries = payload.get("events")
    if not isinstance(entries, (list, tuple)):
        return []
    events: list[UnibetEvent] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        event = entry.get("event")
        if not isinstance(event, Mapping):
            continue
        raw_id = event.get("id")
        home = str(event.get("homeName") or "").strip()
        away = str(event.get("awayName") or "").strip()
        if raw_id is None or not home or not away:
            continue
        event_id = str(raw_id)
        if event_id in seen:
            continue
        seen.add(event_id)
        offer = _match_offer(entry.get("betOffers"))
        prices = _outcome_prices(offer)
        group = str(event.get("group") or "").strip()
        events.append(
            UnibetEvent(
                event_id=event_id,
                home=home,
                away=away,
                start=_utc(event.get("start")),
                league=group or None,
                odds_1=prices["1"],
                odds_x=prices["X"],
                odds_2=prices["2"],
                captured_at=at,
                raw=dict(offer) if offer is not None else None,
            )
        )
    return events


def _retry_delay(response: httpx.Response) -> float:
    """Honour ``Retry-After`` when it is a sane number of seconds."""
    try:
        delay = float(response.headers.get("Retry-After", ""))
    except (TypeError, ValueError):
        return DEFAULT_RETRY_DELAY
    return max(0.0, min(delay, MAX_RETRY_DELAY))


def fetch_football_offers(
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> list[UnibetEvent]:
    """Fetch the Belgian football list view once, retrying a 429 once.

    A single polite retry covers the ordinary rate limit; a second 429 or any
    other non-200 answer raises :class:`UnibetError`. Pass ``client`` to reuse
    an ``httpx.Client`` (the tests inject a ``MockTransport``).
    """
    owned = client is None
    http = client or httpx.Client(
        base_url=BASE_URL,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    params = {"lang": "en_GB", "market": "BE", "useCombined": "true"}
    try:
        response = http.get(LIST_VIEW_PATH, params=params)
        if response.status_code == 429:
            time.sleep(_retry_delay(response))
            response = http.get(LIST_VIEW_PATH, params=params)
        if response.status_code != 200:
            raise UnibetError(
                f"kambi listView returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise UnibetError("kambi listView returned invalid JSON") from error
    except httpx.HTTPError as error:
        raise UnibetError(
            f"kambi listView request failed: {type(error).__name__}"
        ) from error
    finally:
        if owned:
            http.close()
    return parse_list_view(payload)
