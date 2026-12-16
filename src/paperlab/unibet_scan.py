"""Repeatable margin scan of Unibet Belgium's public Kambi list view.

:mod:`paperlab.unibet` captures the football 1X2 line as :class:`UnibetEvent`
rows. This module widens that capture to every sport and every market the feed
exposes, and turns the prices into the quantity that decides whether a model is
even in the game: the overround (``sum(1 / decimal_price)``), or equivalently
the margin the book charges on each side of a market.

The feed is the same ``listView/{sport}`` endpoint, so :func:`fetch_offers`
reuses :data:`paperlab.unibet.BASE_URL` and the same single retry on HTTP 429.
Officially exposed markets at the time of writing are ``Full Time`` and
``Total Goals`` for football, and ``Match Odds``, ``Total Games`` and
``Game Handicap`` for tennis. There is no draw-no-bet, Asian handicap, BTTS or
correct-score market, so no cross-market arbitrage is constructible here and
none is attempted.

Two parsing rules keep the numbers honest:

* Prices are milliodds: ``"odds": 2450`` is decimal ``2.45``.
* An outcome is usable only when ``status == "OPEN"`` **and** its odds are
  present. Suspended outcomes come back with ``odds: null``; treating them as a
  price or as a zero-information outcome manufactures sub-1.0 overrounds that
  do not exist. A market therefore counts only when every outcome is OPEN and
  priced, which is enforced in :func:`_iter_valid_markets`.

Totals outcomes carry the line in millis (``"line": 1500`` is 1.5 goals), which
is kept as its own column: a line is part of a totals market's identity, so two
lines on one event are two markets and are never pooled.

Captures are appended to their own SQLite file, ``data/unibet_scan.db``, keyed
by the UTC hour so a repeated scan inside one hour inserts nothing. That is what
makes :func:`store` idempotent and what lets margins be tracked over time.
"""

from __future__ import annotations

import math
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

import httpx
import numpy as np
import pandas as pd

from .unibet import (
    BASE_URL,
    USER_AGENT,
    UnibetError,
    _retry_delay,
    _utc,
)

SCAN_DB_NAME = "unibet_scan.db"

#: Long (tidy) frame: one row per outcome, suspended outcomes included.
COLUMNS = [
    "sport",
    "event_id",
    "event_name",
    "start_time",
    "country",
    "competition",
    "market",
    "market_type",
    "n_outcomes",
    "selection",
    "selection_type",
    "price",
    "line",
    "status",
]

#: One row per event+market+line that is fully OPEN and priced.
MARKET_COLUMNS = [
    "sport",
    "event_id",
    "event_name",
    "start_time",
    "country",
    "competition",
    "market",
    "market_type",
    "n_outcomes",
    "line",
    "overround",
]

#: The market that carries the headline price for a sport, used by the CLI.
PRIMARY_MARKETS = {"football": "Full Time", "tennis": "Match Odds"}

#: Left-closed price bands; ``6+`` is the open-ended last bucket.
BAND_EDGES = (1.0, 1.3, 1.6, 2.2, 3.5, 6.0, math.inf)
BAND_LABELS = ("1.0-1.3", "1.3-1.6", "1.6-2.2", "2.2-3.5", "3.5-6", "6+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    capture_bucket TEXT NOT NULL,
    sport TEXT NOT NULL,
    event_id TEXT NOT NULL,
    event_name TEXT,
    start_time TEXT,
    country TEXT,
    competition TEXT,
    market TEXT NOT NULL,
    market_type TEXT,
    n_outcomes INTEGER NOT NULL,
    selection TEXT NOT NULL,
    selection_type TEXT,
    price REAL,
    line REAL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scan_captured ON scan_outcomes(captured_at);
CREATE INDEX IF NOT EXISTS idx_scan_event ON scan_outcomes(event_id);
"""

#: Applied after :data:`SCHEMA` and the migration, because the live table
#: predates the ``line`` column and the index names it. ``COALESCE(line, -1.0)``
#: keeps an outcome without a line unique: SQLite treats NULLs in a unique index
#: as distinct, which would let every re-scan of a 1X2 market insert again.
LINE_INDEX = """
DROP INDEX IF EXISTS idx_scan_unique;
CREATE UNIQUE INDEX IF NOT EXISTS idx_scan_outcomes_unique
    ON scan_outcomes(
        sport, event_id, market, market_type, selection,
        COALESCE(line, -1.0), capture_bucket
    );
"""

_INSERT = """
INSERT INTO scan_outcomes (
    captured_at, capture_bucket, sport, event_id, event_name, start_time,
    country, competition, market, market_type, n_outcomes, selection,
    selection_type, price, line, status
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT DO NOTHING
"""


def scan_db_path(ctx: Any) -> Path:
    return ctx.root / "data" / SCAN_DB_NAME


def fetch_offers(
    sport: str,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> Mapping[str, Any]:
    """Fetch one Kambi ``listView/{sport}`` payload, retrying a 429 once.

    ``sport`` is the URL token the feed uses (``"football"``, ``"tennis"``, …).
    The query parameters and the retry policy mirror
    :func:`paperlab.unibet.fetch_football_offers`; a second 429 or any other
    non-200 answer raises :class:`paperlab.unibet.UnibetError`. Pass ``client``
    to reuse an ``httpx.Client`` (the tests inject a ``MockTransport``).
    """
    token = str(sport or "").strip().strip("/")
    if not token or not all(char.isalnum() or char in "_-" for char in token):
        raise ValueError(f"invalid sport token: {sport!r}")
    owned = client is None
    http = client or httpx.Client(
        base_url=BASE_URL,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    params = {"lang": "en_GB", "market": "BE", "useCombined": "true"}
    path = f"/listView/{token}"
    try:
        response = http.get(path, params=params)
        if response.status_code == 429:
            time.sleep(_retry_delay(response))
            response = http.get(path, params=params)
        if response.status_code != 200:
            raise UnibetError(f"kambi listView/{token} returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as error:
            raise UnibetError("kambi listView returned invalid JSON") from error
    except httpx.HTTPError as error:
        raise UnibetError(
            f"kambi listView/{token} request failed: {type(error).__name__}"
        ) from error
    finally:
        if owned:
            http.close()
    if not isinstance(payload, Mapping):
        raise UnibetError("kambi listView returned an unexpected payload")
    return payload


def _milliodds(value: Any) -> float:
    """``2450`` -> ``2.45``; missing or impossible odds -> NaN (never invented)."""
    try:
        odds = float(value)
    except (TypeError, ValueError):
        return math.nan
    if not math.isfinite(odds) or odds <= 0:
        return math.nan
    return odds / 1000.0


def _line(value: Any) -> float:
    """``1500`` -> ``1.5``; a missing line -> NaN (never guessed)."""
    try:
        line = float(value)
    except (TypeError, ValueError):
        return math.nan
    if not math.isfinite(line):
        return math.nan
    return line / 1000.0


def _label(node: Any, *keys: str) -> str | None:
    if not isinstance(node, Mapping):
        return None
    for key in keys:
        value = str(node.get(key) or "").strip()
        if value:
            return value
    return None


def _grouping(
    path: Any, group: Any
) -> tuple[str | None, str | None]:
    """``(country, competition)`` from a Kambi ``event.path``.

    The live feed nests ``[sport, country/tour, competition]``, so the country
    is index 1 and the competition index 2. If a payload ever arrives without
    the leading sport node the same code degrades to ``[country, competition]``.
    """
    names: list[str | None] = []
    if isinstance(path, (list, tuple)):
        for node in path:
            names.append(_label(node, "name", "englishName"))
    if len(names) >= 3:
        country, competition = names[1], names[2]
    elif len(names) == 2:
        country, competition = names[0], names[1]
    elif len(names) == 1:
        country, competition = None, names[0]
    else:
        country = competition = None
    if competition is None:
        competition = str(group or "").strip() or None
    return country, competition


def _empty_frame() -> pd.DataFrame:
    frame = pd.DataFrame({column: pd.Series(dtype="object") for column in COLUMNS})
    frame["n_outcomes"] = pd.Series(dtype="int64")
    frame["price"] = pd.Series(dtype="float64")
    frame["line"] = pd.Series(dtype="float64")
    return frame


def parse_markets(
    payload: Mapping[str, Any] | None,
    sport: str,
    captured_at: datetime | None = None,
) -> pd.DataFrame:
    """Long frame of every priced and unpriced outcome in a list view.

    One row per outcome with the market, selection and status. Suspended
    outcomes are kept so callers can see why a market was excluded, but their
    ``price`` is NaN: a suspended quote is not a price. Markets and events with
    missing names are skipped only when they carry no outcomes to report.
    """
    at = _utc(captured_at) or datetime.now(timezone.utc)
    records: list[dict[str, Any]] = []
    if isinstance(payload, Mapping):
        entries = payload.get("events")
    else:
        entries = None
    if isinstance(entries, (list, tuple)):
        seen: set[str] = set()
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            event = entry.get("event")
            if not isinstance(event, Mapping):
                continue
            raw_id = event.get("id")
            if raw_id is None:
                continue
            event_id = str(raw_id)
            if event_id in seen:
                continue
            offers = entry.get("betOffers")
            if offers is not None and not isinstance(offers, (list, tuple)):
                continue
            seen.add(event_id)
            home = str(event.get("homeName") or "").strip()
            away = str(event.get("awayName") or "").strip()
            event_name = (
                str(event.get("englishName") or "").strip()
                or (f"{home} - {away}" if home and away else home or away)
                or event_id
            )
            start = _utc(event.get("start"))
            start_time = start.isoformat() if start is not None else None
            country, competition = _grouping(event.get("path"), event.get("group"))
            for offer in offers or []:
                if not isinstance(offer, Mapping):
                    continue
                market = _label(offer.get("criterion"), "englishLabel", "label")
                outcomes = offer.get("outcomes")
                if market is None or not isinstance(outcomes, (list, tuple)):
                    continue
                market_type = _label(
                    offer.get("betOfferType"), "englishName", "name"
                )
                n_outcomes = len(outcomes)
                for outcome in outcomes:
                    if not isinstance(outcome, Mapping):
                        continue
                    selection = _label(outcome, "label", "englishLabel", "type")
                    if selection is None:
                        continue
                    records.append(
                        {
                            "sport": str(sport),
                            "event_id": event_id,
                            "event_name": event_name,
                            "start_time": start_time,
                            "country": country,
                            "competition": competition,
                            "market": market,
                            "market_type": market_type,
                            "n_outcomes": n_outcomes,
                            "selection": selection,
                            "selection_type": _label(outcome, "type"),
                            "price": _milliodds(outcome.get("odds")),
                            "line": _line(outcome.get("line")),
                            "status": str(outcome.get("status") or "OPEN")
                            .strip()
                            .upper(),
                        }
                    )
    if not records:
        frame = _empty_frame()
    else:
        frame = pd.DataFrame(records, columns=COLUMNS)
        frame["n_outcomes"] = frame["n_outcomes"].astype("int64")
        frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
        frame["line"] = pd.to_numeric(frame["line"], errors="coerce")
    frame.attrs["captured_at"] = at.isoformat()
    return frame


def _iter_valid_markets(
    frame: pd.DataFrame | None,
) -> Iterator[tuple[dict[str, Any], pd.DataFrame]]:
    """Yield ``(market record, outcome rows)`` for fully OPEN, priced markets.

    A market is measurable only when its rows are exactly the outcomes of a
    single offer, every status is ``OPEN`` and every price is a finite decimal
    price of at least 1.0. That last condition is the suspended-outcome guard:
    a half-quoted market is dropped rather than summed. Offers are grouped by
    their line as well, so Unibet's 2.5 and 2.75 totals on one event stay two
    markets instead of merging into a four-outcome one.
    """
    if frame is None or frame.empty:
        return
    keys = ["sport", "event_id", "market", "market_type"]
    has_line = "line" in frame.columns
    if has_line:
        keys.append("line")
    for key, group in frame.groupby(keys, sort=True, dropna=False):
        n_outcomes = int(group["n_outcomes"].iloc[0])
        if n_outcomes < 2 or len(group) != n_outcomes:
            continue
        if not group["status"].eq("OPEN").all():
            continue
        prices = pd.to_numeric(group["price"], errors="coerce").to_numpy(
            dtype=float
        )
        if not np.isfinite(prices).all() or (prices < 1.0).any():
            continue
        first = group.iloc[0]
        raw_line = key[4] if has_line else None
        yield (
            {
                "sport": str(key[0]),
                "event_id": str(key[1]),
                "event_name": first["event_name"],
                "start_time": first["start_time"],
                "country": first["country"],
                "competition": first["competition"],
                "market": str(key[2]),
                "market_type": None if pd.isna(key[3]) else str(key[3]),
                "n_outcomes": n_outcomes,
                "line": (
                    None
                    if raw_line is None or pd.isna(raw_line)
                    else float(raw_line)
                ),
                "overround": float(np.sum(1.0 / prices)),
            },
            group,
        )


def _market_frame(frame: pd.DataFrame | None) -> pd.DataFrame:
    records = [record for record, _ in _iter_valid_markets(frame)]
    if not records:
        return pd.DataFrame(columns=MARKET_COLUMNS)
    return pd.DataFrame(records, columns=MARKET_COLUMNS)


def _aggregate(
    markets: pd.DataFrame, keys: list[str]
) -> pd.DataFrame:
    columns = [*keys, "n", "median", "mean", "margin", "n_outcomes"]
    if markets.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for key, group in markets.groupby(keys, sort=True, dropna=False):
        if not isinstance(key, tuple):
            key = (key,)
        overrounds = group["overround"].to_numpy(dtype=float)
        counts = group["n_outcomes"].to_numpy(dtype=int)
        per_side = (overrounds - 1.0) / counts
        record: dict[str, Any] = dict(zip(keys, key))
        record.update(
            {
                "n": int(len(group)),
                "median": float(np.median(overrounds)),
                "mean": float(overrounds.mean()),
                "margin": float(np.median(per_side)),
                "n_outcomes": int(counts[0]) if (counts == counts[0]).all() else None,
            }
        )
        rows.append(record)
    return pd.DataFrame(rows, columns=columns)


def market_margins(frame: pd.DataFrame | None) -> dict[str, pd.DataFrame]:
    """Overround per competition, sport, market and country.

    ``margin`` is the implied per-side margin ``(overround - 1) / n_outcomes``,
    taken as the median over markets (identical to ``(median - 1) / n`` when the
    market has a fixed number of outcomes). Only markets where every outcome is
    OPEN and priced are counted; see :func:`_iter_valid_markets`.
    """
    markets = _market_frame(frame)
    return {
        "by_competition": _aggregate(
            markets, ["sport", "competition", "market"]
        ),
        "by_country": _aggregate(
            markets, ["sport", "country", "market"]
        ),
        "by_market": _aggregate(markets, ["sport", "market"]),
        "by_sport": _aggregate(markets, ["sport"]),
    }


def price_band(price: Any) -> str | None:
    """Band label for a decimal price; ``None`` when it is not a usable price."""
    try:
        value = float(price)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 1.0:
        return None
    for low, high, label in zip(BAND_EDGES, BAND_EDGES[1:], BAND_LABELS):
        if low <= value < high:
            return label
    return BAND_LABELS[-1]


def margin_by_price_band(
    frame: pd.DataFrame | None,
) -> dict[str, pd.DataFrame]:
    """Median overround per price band, 3-way and 2-way markets separately.

    Every selection of a measurable market is bucketed by its own decimal price
    and carries that market's overround. Each bucket then reports the count of
    selections and the median overround. A flat median across bands means the
    book spreads its margin evenly instead of overcharging longshots.
    """
    columns = ["band", "selections", "median", "mean"]
    buckets: dict[str, list[tuple[str, float]]] = {
        "3-way": [],
        "2-way": [],
    }
    for record, group in _iter_valid_markets(frame):
        way = f"{record['n_outcomes']}-way"
        if way not in buckets:
            continue
        for price in group["price"].to_numpy(dtype=float):
            band = price_band(price)
            if band is None:
                continue
            buckets[way].append((band, record["overround"]))
    result: dict[str, pd.DataFrame] = {}
    for way, observations in buckets.items():
        frame_way = pd.DataFrame(observations, columns=["band", "overround"])
        rows: list[dict[str, Any]] = []
        for band in BAND_LABELS:
            values = frame_way.loc[
                frame_way["band"] == band, "overround"
            ].to_numpy(dtype=float)
            rows.append(
                {
                    "band": band,
                    "selections": int(values.size),
                    "median": float(np.median(values)) if values.size else math.nan,
                    "mean": float(values.mean()) if values.size else math.nan,
                }
            )
        result[way] = pd.DataFrame(rows, columns=columns)
    return result


def find_arbitrage(frame: pd.DataFrame | None) -> list[dict[str, Any]]:
    """Markets whose fully OPEN, priced overround is below 1.0.

    That is a guaranteed-profit Dutch book at a single bookmaker: staking
    ``(1 / price) / overround`` on each outcome returns ``1 / overround``
    whatever happens. Suspended or partially quoted markets never qualify, so
    the known false positive cannot fire. Returns records sorted by overround,
    each with the stake split and the guaranteed profit per unit staked.
    """
    found: list[dict[str, Any]] = []
    for record, group in _iter_valid_markets(frame):
        overround = float(record["overround"])
        if overround >= 1.0:
            continue
        prices = pd.to_numeric(group["price"], errors="coerce").to_numpy(
            dtype=float
        )
        inverse = 1.0 / prices
        stakes = inverse / inverse.sum()
        found.append(
            {
                **record,
                "profit": 1.0 / overround - 1.0,
                "prices": {
                    str(selection): float(price)
                    for selection, price in zip(group["selection"], prices)
                },
                "stakes": {
                    str(selection): float(stake)
                    for selection, stake in zip(group["selection"], stakes)
                },
            }
        )
    found.sort(key=lambda row: row["overround"])
    return found


def _stamp(value: datetime | str | None) -> str:
    return (_utc(value) or datetime.now(timezone.utc)).isoformat(
        timespec="seconds"
    )


def capture_bucket(value: datetime | str | None) -> str:
    """UTC date and hour, e.g. ``2026-10-30T22``; the idempotency window."""
    return (_utc(value) or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H")


@contextmanager
def _store(ctx: Any) -> Iterator[sqlite3.Connection]:
    path = scan_db_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.executescript(LINE_INDEX)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(scan_outcomes)").fetchall()
    }
    if "line" not in columns:
        conn.execute("ALTER TABLE scan_outcomes ADD COLUMN line REAL")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NaT:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


def store(
    frame: pd.DataFrame,
    ctx: Any,
    captured_at: datetime | str | None = None,
) -> int:
    """Append a capture to ``data/unibet_scan.db``; return rows inserted.

    The capture timestamp defaults to ``frame.attrs["captured_at"]`` and is
    bucketed to the UTC hour. The unique index covers the bucket, so re-running
    the scan inside the same hour inserts nothing and the first capture of the
    hour wins. Suspended outcomes are stored with a NULL price, never a guess,
    and an outcome without a line with a NULL line.
    """
    if frame is None or frame.empty:
        return 0
    at = _resolve_captured(frame, captured_at)
    stamp = _stamp(at)
    bucket = capture_bucket(at)
    rows: list[tuple[Any, ...]] = []
    for row in frame.itertuples(index=False):
        price = getattr(row, "price")
        try:
            price_value = float(price)
        except (TypeError, ValueError):
            price_value = math.nan
        line = getattr(row, "line", math.nan)
        try:
            line_value = float(line)
        except (TypeError, ValueError):
            line_value = math.nan
        rows.append(
            (
                stamp,
                bucket,
                str(getattr(row, "sport")),
                str(getattr(row, "event_id")),
                _text(getattr(row, "event_name")),
                _text(getattr(row, "start_time")),
                _text(getattr(row, "country")),
                _text(getattr(row, "competition")),
                str(getattr(row, "market")),
                _text(getattr(row, "market_type")),
                int(getattr(row, "n_outcomes")),
                str(getattr(row, "selection")),
                _text(getattr(row, "selection_type")),
                None if math.isnan(price_value) else price_value,
                None if math.isnan(line_value) else line_value,
                str(getattr(row, "status")),
            )
        )
    with _store(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_INSERT, rows)
        return int(conn.total_changes - before)


def _resolve_captured(
    frame: pd.DataFrame, captured_at: datetime | str | None
) -> datetime:
    if captured_at is not None:
        parsed = _utc(captured_at)
        if parsed is not None:
            return parsed
    attrs = getattr(frame, "attrs", None) or {}
    raw = attrs.get("captured_at")
    if raw:
        parsed = _utc(raw)
        if parsed is not None:
            return parsed
    return datetime.now(timezone.utc)
