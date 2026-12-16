"""Value betting at a soft book against Pinnacle as the sharp reference.

Seven predictive models were falsified against sharp closing prices, so the
remaining evidenced route is price-based: find a price at Unibet that is wrong
relative to the sharp market and bet it. The edge is measured on the fair
probability implied by Pinnacle's own line,

    edge = p_fair * unibet_price - 1,

and a candidate counts only when ``edge`` clears the per-selection margin
Unibet charges on that competition plus a cushion for the de-vig error.

The join is deliberately conservative. A Unibet event is matched to one Odds
API event on the same UTC date with fuzzy names (abbreviations such as
``Man City`` for ``Manchester City`` are expected); the same fixture list is
then joined market by market. Anything that cannot be matched is counted in
``frame.attrs["stats"]`` and never silently dropped.

Two market families are understood: ``h2h`` (two-way and three-way) and
``totals``. A totals candidate's market label carries its own line
(``"totals 2.5"``) because ``(event_id, market, selection)`` is the key used to
measure closing-line value, and two totals lines on one match are different
bets. The line is taken from the Unibet outcome and a totals selection is paired
only with a Pinnacle quote at the same line: a 2.5 offer is never compared with
a 2.75 one.

The margin that a candidate must beat is measured, not guessed. Every scan also
writes the fully-priced 1X2 overround per competition into ``margins``, which
costs nothing because the Kambi capture is free. Once a competition has
``MIN_MARGIN_EVENTS`` accumulated events the measured per-side margin replaces
the table in :data:`DEFAULT_MARGINS`; until then the table is used and each
candidate records which of the two it used in ``margin_source``.

Entries, quotes and Unibet's own prices are appended to
``data/unibet_scan.db`` (``value_candidates``, ``value_quotes`` and
``unibet_prices``) with a SHA-1 idempotency key over the natural key and the UTC
capture hour, so a repeated scan inside one hour inserts nothing. The Kalshi
ledger is untouched.

``unibet_prices`` is filled from the same free capture: every scan records the
1X2 and totals prices it already sees for every event starting inside the next
few hours, not only the handful that were flagged. That is what lets
closing-line value be measured on the whole candidate set rather than on the few
bets that got a paid closing capture.

CLV needs a price captured close to kick-off, so a dedicated closing scan
stores both books in ``closes`` for the competitions that hold a value bet
entering the window: the Pinnacle row is the sharp reference used for the fair
probability, and the Unibet row is the book actually bet at, which is the only
price CLV can be measured against. :func:`closing_price` reads the Pinnacle
close and falls back to the last ordinary scan; :func:`unibet_closing_price`
reads the Unibet close and never falls back, so a bet without one reports
``clv_price`` as missing instead of substituting another book's price.
Settlement reads the Odds API scores and writes
``result``, ``payout``, ``profit`` and ``settled_at`` back onto the candidate,
and every metered capture is recorded in ``captures`` so the free tier's 500
monthly credits can be audited.
"""

from __future__ import annotations

import hashlib
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Mapping

import numpy as np
import pandas as pd
from scipy import stats

from .lineup_model import _score
from .sharp import BOOK, QUOTE_COLUMNS
from .unibet import _utc
from .unibet_scan import capture_bucket, scan_db_path, _iter_valid_markets

DEFAULT_CUSHION = 0.01

#: The soft book. Its closes are stored in ``closes`` with this source label.
UNIBET_BOOK = "unibet"

#: Per-selection margin measured from live Unibet (Kambi) captures. Keys are
#: normalised competition labels; see :func:`margin_for`.
DEFAULT_MARGINS: dict[str, float] = {
    "england": 0.0242,
    "germany": 0.0220,
    "belgium": 0.0111,
    "atp": 0.0260,
    "wta": 0.0260,
    "challenger": 0.0323,
    "itf": 0.0410,
    "other": 0.0388,
}
FALLBACK_MARGIN = DEFAULT_MARGINS["other"]

#: A competition's measured margin replaces the table once it holds this many
#: accumulated events, counted across every stored scan.
MIN_MARGIN_EVENTS = 50

#: The label Kambi uses for the 1X2 market, the one the margin is measured on.
H2H_MARKET_LABEL = "full time"

#: A second sharp reference used to check Pinnacle. The exchange is a traded
#: market with no margin, so when the two disagree the fair price is not
#: established and the selection must not be called value. Observed: the median
#: disagreement is 0.76pp, but a stale Pinnacle quote can be 20pp out and
#: manufacture an edge of +100%.
EXCHANGE_BOOK = "betfair_ex_eu"

#: Allowed gap in probability between the two sharp references.
SHARP_GAP = 0.05

#: First match wins: a competition containing both ``atp`` and ``challenger``
#: is a Challenger event, and is priced at the Challenger margin.
_MARGIN_TOKENS = {
    "challenger": "challenger",
    "itf": "itf",
    "atp": "atp",
    "wta": "wta",
    "england": "england",
    "german": "germany",
    "belgi": "belgium",
}

_SPORT_PREFIXES = {"football": ("soccer",), "tennis": ("tennis",)}

_H2H_LABELS = {"full time", "match odds", "1x2", "moneyline", "h2h"}
_TOTAL_PREFIXES = ("total goals", "total games", "total points", "totals")

_ROLE_NAMES = {
    "OT_ONE": "home",
    "OT_CROSS": "draw",
    "OT_TWO": "away",
    "OT_OVER": "over",
    "OT_UNDER": "under",
}
_LABEL_ROLES = {"1": "home", "x": "draw", "2": "away"}

NAME_THRESHOLD = 85.0

# Kambi lists esports and simulated fixtures under football with the players'
# handles in the team name ("Chelsea (drksd3)"), and they fuzzy-match real
# fixtures convincingly. A phantom match invents an edge, so they are dropped.
_HANDLE_RE = re.compile(r"\([A-Za-z0-9_]{2,}\)")
_SIMULATED_WORDS = ("esport", "simulated", "video game", "virtual")


def _is_simulated(*values: Any) -> bool:
    for value in values:
        text = str(value or "").casefold()
        if not text:
            continue
        if any(word in text for word in _SIMULATED_WORDS):
            return True
        if _HANDLE_RE.search(text):
            return True
    return False

CANDIDATE_COLUMNS = [
    "event_id",
    "sport",
    "sport_key",
    "competition",
    "home",
    "away",
    "start_time",
    "market",
    "selection",
    "unibet_price",
    "p_fair",
    "edge",
    "p_fair_alt",
    "sharp_gap",
    "margin",
    "margin_source",
    "threshold",
    "is_value",
    "captured_at",
]

CLOSE_COLUMNS = [
    "event_id",
    "market",
    "selection",
    "price",
    "captured_at",
    "commence_time",
    "sport_key",
]

#: One row per Unibet price: ``selection`` is the role, ``market`` the label
#: produced by :func:`market_label` so it lines up with ``value_candidates``.
#: ``home``, ``away`` and ``start_time`` are the keys the Kambi feed shares with
#: the Odds API event, since the two reports use different event ids.
UNIBET_PRICE_COLUMNS = [
    "captured_at",
    "event_id",
    "home",
    "away",
    "start_time",
    "market",
    "line",
    "selection",
    "price",
]

VALUE_SCHEMA = """
CREATE TABLE IF NOT EXISTS competition_keys (
    competition TEXT PRIMARY KEY,
    sport_key TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS value_quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    captured_at TEXT NOT NULL,
    event_id TEXT NOT NULL,
    sport_key TEXT NOT NULL,
    league TEXT,
    home TEXT,
    away TEXT,
    commence_time TEXT,
    bookmaker TEXT NOT NULL,
    market TEXT NOT NULL,
    market_key TEXT NOT NULL,
    line REAL,
    selection TEXT NOT NULL,
    price REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_value_quotes_event
    ON value_quotes(event_id, market, selection);
CREATE INDEX IF NOT EXISTS idx_value_quotes_captured
    ON value_quotes(captured_at);

CREATE TABLE IF NOT EXISTS value_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    captured_at TEXT NOT NULL,
    event_id TEXT NOT NULL,
    sport TEXT NOT NULL,
    competition TEXT,
    home TEXT,
    away TEXT,
    start_time TEXT,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    unibet_price REAL NOT NULL,
    p_fair REAL NOT NULL,
    p_fair_alt REAL,
    sharp_gap REAL,
    edge REAL NOT NULL,
    margin REAL NOT NULL,
    margin_source TEXT,
    threshold REAL NOT NULL,
    is_value INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_value_candidates_event
    ON value_candidates(event_id, market, selection);
CREATE INDEX IF NOT EXISTS idx_value_candidates_captured
    ON value_candidates(captured_at);

CREATE TABLE IF NOT EXISTS closes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    event_id TEXT NOT NULL,
    market TEXT NOT NULL,
    line REAL,
    selection TEXT NOT NULL,
    price REAL NOT NULL,
    captured_at TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_closes_event
    ON closes(event_id, market, selection);

CREATE TABLE IF NOT EXISTS unibet_prices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    captured_at TEXT NOT NULL,
    event_id TEXT NOT NULL,
    home TEXT,
    away TEXT,
    start_time TEXT,
    market TEXT NOT NULL,
    line REAL,
    selection TEXT NOT NULL,
    price REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_unibet_prices_event
    ON unibet_prices(event_id, market, selection);
CREATE INDEX IF NOT EXISTS idx_unibet_prices_captured
    ON unibet_prices(captured_at);

CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    sport_keys TEXT NOT NULL,
    markets TEXT,
    credits_spent INTEGER NOT NULL,
    credits_remaining INTEGER
);
CREATE INDEX IF NOT EXISTS idx_captures_captured
    ON captures(captured_at);

CREATE TABLE IF NOT EXISTS margins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    sport TEXT NOT NULL,
    competition TEXT NOT NULL,
    events INTEGER NOT NULL,
    overround REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_margins_unique
    ON margins(sport, competition, substr(captured_at, 1, 13));
"""

#: Settlement columns added to an existing ``value_candidates`` table.
SETTLEMENT_COLUMNS = {
    "result": "TEXT",
    "payout": "REAL",
    "profit": "REAL",
    "settled_at": "TEXT",
    "margin_source": "TEXT",
    "p_fair_alt": "REAL",
    "sharp_gap": "REAL",
}

_QUOTE_INSERT = """
INSERT INTO value_quotes (
    dedup_key, captured_at, event_id, sport_key, league, home, away,
    commence_time, bookmaker, market, market_key, line, selection, price
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(dedup_key) DO NOTHING
"""

_CANDIDATE_INSERT = """
INSERT INTO value_candidates (
    dedup_key, captured_at, event_id, sport, competition, home, away,
    start_time, market, selection, unibet_price, p_fair, p_fair_alt,
    sharp_gap, edge, margin, margin_source, threshold, is_value
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(dedup_key) DO NOTHING
"""
_CLOSE_INSERT = """
INSERT INTO closes (
    dedup_key, event_id, market, line, selection, price, captured_at, source
) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(dedup_key) DO NOTHING
"""
_UNIBET_PRICE_INSERT = """
INSERT INTO unibet_prices (
    dedup_key, captured_at, event_id, home, away, start_time, market, line,
    selection, price
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(dedup_key) DO NOTHING
"""

_MARGIN_INSERT = """
INSERT INTO margins (
    captured_at, sport, competition, events, overround
) VALUES (?, ?, ?, ?, ?)
ON CONFLICT DO NOTHING
"""

#: ``margin_series`` output: one row per competition across every capture.
MARGIN_COLUMNS = [
    "sport",
    "competition",
    "captures",
    "events",
    "median_overround",
    "margin",
]


def devig_power(
    prices: list[float] | tuple[float, ...], method: str = "power"
) -> tuple[float, ...] | None:
    """De-vigged probabilities for a two-way or three-way price list.

    ``power`` solves ``sum((1/o_i) ** k) == 1`` by bisection and normalises,
    identical to :func:`paperlab.football_schema.power` for three-way markets;
    ``proportional`` is the normalised inverse price. Unusable prices yield
    ``None`` rather than a guess.
    """
    if method not in {"power", "proportional"}:
        raise ValueError(f"unknown de-vig method {method!r}")
    values: list[float] = []
    for price in prices:
        try:
            value = float(price)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(value) or value <= 1.0:
            return None
        values.append(value)
    if len(values) < 2:
        return None
    inverse = [1.0 / value for value in values]
    if method == "proportional":
        total = sum(inverse)
        return tuple(value / total for value in inverse)
    low, high = 1.0, 6.0
    for _ in range(80):
        mid = (low + high) / 2.0
        total = sum(value**mid for value in inverse)
        if total > 1.0:
            low = mid
        else:
            high = mid
    k = (low + high) / 2.0
    powered = [value**k for value in inverse]
    total = sum(powered)
    return tuple(value / total for value in powered)


def margin_label(competition: Any, country: Any = None) -> str:
    text = " ".join(str(value or "") for value in (country, competition))
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _override(
    overrides: Mapping[str, float] | None, competition: Any
) -> float | None:
    if not overrides:
        return None
    label = str(competition or "").strip()
    if not label:
        return None
    try:
        value = overrides[label]
    except (KeyError, TypeError):
        return None
    try:
        margin = float(value)
    except (TypeError, ValueError):
        return None
    return margin if math.isfinite(margin) else None


def margin_for(
    competition: Any,
    country: Any = None,
    overrides: Mapping[str, float] | None = None,
) -> float:
    """Per-selection margin for a competition label.

    Country is included because Unibet names the competition but the country
    node is what says England/Germany/Belgium. A measured margin in
    ``overrides`` (see :func:`measured_margins`) wins over the table, keyed on
    the competition label itself; anything unrecognised falls back to the
    generic margin.
    """
    measured = _override(overrides, competition)
    if measured is not None:
        return measured
    label = margin_label(competition, country)
    for token, key in _MARGIN_TOKENS.items():
        if token in label:
            return DEFAULT_MARGINS[key]
    return FALLBACK_MARGIN


def is_value(edge: float, margin: float, cushion: float = DEFAULT_CUSHION) -> bool:
    return bool(edge >= margin + cushion)


def market_label(market_key: str, line: float | None = None) -> str:
    if line is None or (isinstance(line, float) and math.isnan(line)):
        return str(market_key)
    return f"{market_key} {line:g}"


def sport_matches(sport: Any, sport_key: Any) -> bool:
    prefixes = _SPORT_PREFIXES.get(str(sport or "").strip().lower())
    if not prefixes:
        return True
    key = str(sport_key or "").strip().lower()
    return any(key.startswith(prefix) for prefix in prefixes)


def _empty_candidates() -> pd.DataFrame:
    frame = pd.DataFrame(
        {column: pd.Series(dtype="object") for column in CANDIDATE_COLUMNS}
    )
    for column in ("unibet_price", "p_fair", "edge", "margin", "threshold"):
        frame[column] = pd.Series(dtype="float64")
    frame["is_value"] = pd.Series(dtype="bool")
    return frame


def _prepare_quotes(quote_frame: Any) -> pd.DataFrame:
    if not isinstance(quote_frame, pd.DataFrame) or quote_frame.empty:
        return pd.DataFrame(columns=QUOTE_COLUMNS)
    if set(QUOTE_COLUMNS) - set(quote_frame.columns):
        return pd.DataFrame(columns=QUOTE_COLUMNS)
    frame = quote_frame.copy()
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    frame["line"] = pd.to_numeric(frame["line"], errors="coerce")
    frame = frame[frame["price"] > 1.0]
    for column in ("event_id", "sport_key", "bookmaker", "market_key", "selection"):
        frame[column] = frame[column].astype(str)
    return frame.reset_index(drop=True)


def _split_event_name(name: Any) -> tuple[str, str]:
    home, _, away = str(name or "").partition(" - ")
    return home.strip(), away.strip()


def _event_rows(unibet_frame: Any) -> pd.DataFrame:
    columns = [
        "sport",
        "event_id",
        "event_name",
        "home",
        "away",
        "start_time",
        "country",
        "competition",
    ]
    if not isinstance(unibet_frame, pd.DataFrame) or unibet_frame.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for key, group in unibet_frame.groupby(
        ["sport", "event_id"], sort=False, dropna=False
    ):
        first = group.iloc[0]
        if _is_simulated(
            first["event_name"], first["country"], first["competition"]
        ):
            continue
        home, away = _split_event_name(first["event_name"])
        rows.append(
            {
                "sport": str(key[0]),
                "event_id": str(key[1]),
                "event_name": first["event_name"],
                "home": home,
                "away": away,
                "start_time": first["start_time"],
                "country": first["country"],
                "competition": first["competition"],
            }
        )
    return pd.DataFrame(rows, columns=columns)


def _quote_events(quotes: pd.DataFrame) -> pd.DataFrame:
    columns = ["event_id", "sport_key", "home", "away", "commence_time"]
    if quotes.empty:
        return pd.DataFrame(columns=columns)
    return quotes[columns].drop_duplicates(subset=["event_id"]).reset_index(drop=True)


def _day(value: Any) -> pd.Timestamp | None:
    at = _utc(value)
    return pd.Timestamp(at).normalize() if at is not None else None


def _orientation(
    home: str, away: str, quote_home: str, quote_away: str, sport: str
) -> tuple[float, bool]:
    direct = min(_score(home, quote_home), _score(away, quote_away))
    if direct >= NAME_THRESHOLD or str(sport).strip().lower() != "tennis":
        return direct, False
    swapped = min(_score(home, quote_away), _score(away, quote_home))
    return (swapped, True) if swapped > direct else (direct, False)


def _match_events(
    events: pd.DataFrame, quote_events: pd.DataFrame
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[str]]:
    by_day: dict[pd.Timestamp, list[int]] = {}
    for position, quote in enumerate(quote_events.itertuples(index=False)):
        day = _day(quote.commence_time)
        if day is not None:
            by_day.setdefault(day, []).append(position)
    matches: dict[tuple[str, str], dict[str, Any]] = {}
    unmatched: list[str] = []
    for event in events.itertuples(index=False):
        day = _day(event.start_time)
        best: tuple[float, int, bool] | None = None
        for position in by_day.get(day, []) if day is not None else []:
            quote = quote_events.iloc[position]
            if not sport_matches(event.sport, quote["sport_key"]):
                continue
            score, swapped = _orientation(
                event.home,
                event.away,
                str(quote["home"]),
                str(quote["away"]),
                event.sport,
            )
            if best is None or score > best[0]:
                best = (score, position, swapped)
        if best is not None and best[0] >= NAME_THRESHOLD:
            matches[(str(event.sport), str(event.event_id))] = {
                "quote": quote_events.iloc[best[1]],
                "score": best[0],
                "swapped": best[2],
            }
        else:
            unmatched.append(str(event.event_id))
    return matches, unmatched


def _market_key(market: Any) -> tuple[str | None, float | None]:
    text = " ".join(str(market or "").split()).casefold()
    if text in _H2H_LABELS:
        return "h2h", None
    for prefix in _TOTAL_PREFIXES:
        if text.startswith(prefix):
            return "totals", _label_line(text)
    return None, None


def _label_line(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*$", str(text or ""))
    return float(match.group(1)) if match else None


def _best_name(name: Any, names: list[str]) -> str | None:
    text = str(name or "").strip()
    if not text:
        return None
    best: tuple[float, str] | None = None
    for candidate in names:
        score = _score(text, candidate)
        if best is None or score > best[0]:
            best = (score, candidate)
    return best[1] if best is not None and best[0] >= NAME_THRESHOLD else None


def _first_name(names: list[str], predicate: Any) -> str | None:
    for name in names:
        if predicate(name):
            return name
    return None


def _sharp_name(
    market_key: str,
    selection: Any,
    selection_type: Any,
    quote_home: str,
    quote_away: str,
    names: list[str],
    swapped: bool = False,
) -> str | None:
    label = str(selection or "").strip()
    role = _ROLE_NAMES.get(str(selection_type or "").strip().upper())
    if market_key == "h2h" and role is None:
        role = _LABEL_ROLES.get(label.casefold())
    if market_key == "h2h" and role is not None:
        if role == "draw":
            return _first_name(
                names, lambda name: name.strip().casefold() in {"draw", "tie"}
            )
        if swapped:
            wanted = quote_away if role == "home" else quote_home
        else:
            wanted = quote_home if role == "home" else quote_away
        return _best_name(wanted, names)
    return _best_name(label, names)


def build_candidates(
    unibet_frame: pd.DataFrame,
    quote_frame: pd.DataFrame | None,
    *,
    cushion: float = DEFAULT_CUSHION,
    captured_at: datetime | str | None = None,
    margin_overrides: Mapping[str, float] | None = None,
) -> pd.DataFrame:
    """One row per selection with the Pinnacle fair probability and its edge.

    Unibet events are joined to Odds API events on the same UTC day and fuzzy
    names; only Pinnacle's own quotes are de-vigged. A totals selection is
    matched only against a Pinnacle quote at the same line, taken from the
    Unibet outcome: a selection without a line is dropped rather than compared
    against whichever line the sharp book happens to show.

    ``margin_overrides`` maps a competition label to a measured per-side margin
    (see :func:`measured_margins`); a candidate built with one records
    ``margin_source == "measured"``, every other candidate ``"table"``. The
    returned frame carries ``attrs["stats"]`` with the matched and unmatched
    event counts, so a scan can report what it could not join instead of
    silently shrinking.
    """
    at = _utc(captured_at)
    if at is None and unibet_frame is not None:
        attrs = getattr(unibet_frame, "attrs", None) or {}
        at = _utc(attrs.get("captured_at"))
    at = at or datetime.now(timezone.utc)
    stamp = at.isoformat(timespec="seconds")

    quotes = _prepare_quotes(quote_frame)
    events = _event_rows(unibet_frame)
    # Kambi serves live in-play prices on the same Full Time market once a match
    # kicks off, while The Odds API keeps the last pre-match price. Comparing the
    # two manufactures huge fake edges — the same defect that invalidated the
    # earlier CLV work. Anything already started is dropped.
    in_play = 0
    if not events.empty:
        starts = pd.to_datetime(events["start_time"], utc=True, errors="coerce")
        live = starts.notna() & (starts <= pd.Timestamp(at))
        in_play = int(live.sum())
        events = events[~live].reset_index(drop=True)
    stats: dict[str, Any] = {
        "unibet_events": int(len(events)),
        "events_in_play": in_play,
        "matched_events": 0,
        "unmatched_events": int(len(events)),
        "unmatched_event_ids": [str(value) for value in events["event_id"]],
        "markets_without_sharp": 0,
        "markets_without_line": 0,
        "markets_unmapped": 0,
        "selections_unmapped": 0,
        "selections": 0,
        "quote_rows": int(len(quotes)),
    }

    if events.empty or quotes.empty:
        frame = _empty_candidates()
        frame.attrs.update(
            captured_at=stamp, cushion=float(cushion), stats=stats,
            unmatched_events=stats["unmatched_events"],
        )
        return frame

    matches, unmatched = _match_events(events, _quote_events(quotes))
    stats["matched_events"] = len(matches)
    stats["unmatched_events"] = len(unmatched)
    stats["unmatched_event_ids"] = unmatched

    records: list[dict[str, Any]] = []
    for record, group in _iter_valid_markets(unibet_frame):
        match = matches.get((str(record["sport"]), str(record["event_id"])))
        if match is None:
            continue
        market_key, _ = _market_key(record["market"])
        if market_key is None:
            stats["markets_unmapped"] += 1
            continue
        quote_event = match["quote"]
        sharp = quotes[
            (quotes["event_id"] == str(quote_event["event_id"]))
            & (quotes["market_key"] == market_key)
        ]
        sharp = sharp[sharp["bookmaker"].str.casefold() == BOOK]
        line: float | None = None
        if market_key == "totals":
            raw_line = record["line"]
            if raw_line is None or pd.isna(raw_line):
                stats["markets_without_line"] += 1
                continue
            line = float(raw_line)
            sharp = sharp[
                sharp["line"].notna()
                & np.isclose(
                    sharp["line"].astype(float), line, rtol=0.0, atol=1e-9
                )
            ]
        else:
            sharp = sharp[sharp["line"].isna()]
        sharp = sharp.drop_duplicates(subset=["selection"], keep="last")
        if len(sharp) != int(record["n_outcomes"]):
            stats["markets_without_sharp"] += 1
            continue
        names = [str(value) for value in sharp["selection"]]
        probabilities = devig_power([float(value) for value in sharp["price"]])
        if probabilities is None:
            stats["markets_without_sharp"] += 1
            continue
        p_by_name = dict(zip(names, probabilities))
        exchange = quotes[
            (quotes["event_id"] == str(quote_event["event_id"]))
            & (quotes["market_key"] == market_key)
            & (quotes["bookmaker"].str.casefold() == EXCHANGE_BOOK)
        ]
        if market_key == "totals":
            exchange = exchange[
                exchange["line"].notna()
                & np.isclose(
                    exchange["line"].astype(float), line, rtol=0.0, atol=1e-9
                )
            ]
        else:
            exchange = exchange[exchange["line"].isna()]
        exchange = exchange.drop_duplicates(subset=["selection"], keep="last")
        alt_by_name: dict[str, float] = {}
        if len(exchange) == len(sharp):
            alt = devig_power([float(value) for value in exchange["price"]])
            if alt is not None:
                alt_by_name = dict(
                    zip([str(value) for value in exchange["selection"]], alt)
                )
        competition = record["competition"]
        override = _override(margin_overrides, competition)
        margin = (
            margin_for(competition, record["country"])
            if override is None
            else override
        )
        margin_source = "table" if override is None else "measured"
        market = market_label(market_key, line)
        home, away = _split_event_name(record["event_name"])
        for row in group.itertuples(index=False):
            target = _sharp_name(
                market_key,
                row.selection,
                row.selection_type,
                str(quote_event["home"]),
                str(quote_event["away"]),
                names,
                match["swapped"],
            )
            if target is None:
                stats["selections_unmapped"] += 1
                continue
            price = float(row.price)
            p_fair = float(p_by_name[target])
            p_alt = alt_by_name.get(target)
            gap = None if p_alt is None else abs(p_fair - float(p_alt))
            edge = p_fair * price - 1.0
            flagged = is_value(edge, margin, cushion)
            if flagged and gap is not None and gap > SHARP_GAP:
                # The two sharp references disagree, so there is no agreed fair
                # price to be wrong about. This is what turned a stale Pinnacle
                # quote into a +100% "edge".
                flagged = False
                stats["sharp_disagreements"] = (
                    int(stats.get("sharp_disagreements", 0)) + 1
                )
            records.append(
                {
                    "event_id": str(quote_event["event_id"]),
                    "sport": str(record["sport"]),
                    "sport_key": str(quote_event["sport_key"]),
                    "competition": competition,
                    "home": home,
                    "away": away,
                    "start_time": record["start_time"],
                    "market": market,
                    "selection": target,
                    "unibet_price": price,
                    "p_fair": p_fair,
                    "p_fair_alt": p_alt,
                    "sharp_gap": gap,
                    "edge": edge,
                    "margin": float(margin),
                    "margin_source": margin_source,
                    "threshold": float(margin) + float(cushion),
                    "is_value": flagged,
                    "captured_at": stamp,
                }
            )

    if records:
        frame = pd.DataFrame(records, columns=CANDIDATE_COLUMNS)
        for column in ("unibet_price", "p_fair", "edge", "margin", "threshold"):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame["is_value"] = frame["is_value"].astype(bool)
    else:
        frame = _empty_candidates()
    stats["selections"] = int(len(frame))
    frame.attrs.update(
        captured_at=stamp,
        cushion=float(cushion),
        stats=stats,
        unmatched_events=stats["unmatched_events"],
    )
    return frame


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


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _stamp_and_bucket(value: Any) -> tuple[str, str]:
    at = _utc(value) or datetime.now(timezone.utc)
    return at.isoformat(timespec="seconds"), capture_bucket(at)


def _key(*parts: Any) -> str:
    joined = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()


@contextmanager
def _db(ctx: Any) -> Iterator[sqlite3.Connection]:
    path = scan_db_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(VALUE_SCHEMA)
        _migrate(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(value_candidates)").fetchall()
    }
    for name, column_type in SETTLEMENT_COLUMNS.items():
        if name not in columns:
            conn.execute(
                f"ALTER TABLE value_candidates ADD COLUMN {name} {column_type}"
            )


def prune_quotes(ctx: Any, days: int = 30) -> dict[str, Any]:
    """Delete ordinary scan quotes and Unibet price snapshots older than ``days``.

    A quote stops mattering once its selection has a close, and a bet still
    without one after ``days`` is never going to get one. A stored Unibet price
    older than that can no longer be anyone's closing line either. Closes live in
    their own table and candidates are untouched, so CLV and settlement are
    unaffected. The two tables grow by thousands of rows a day, so this is what
    keeps the database bounded over an eight-month run.
    """
    path = scan_db_path(ctx)
    if not path.exists():
        return {
            "deleted": 0,
            "unibet_prices_deleted": 0,
            "vacuumed": False,
            "bytes_before": 0,
            "bytes_after": 0,
        }
    before = int(path.stat().st_size)
    cutoff = (_now() - pd.Timedelta(days=int(days))).isoformat(timespec="seconds")
    with _db(ctx) as conn:
        cursor = conn.execute(
            "DELETE FROM value_quotes WHERE captured_at < ?", (cutoff,)
        )
        deleted = int(cursor.rowcount or 0)
        cursor = conn.execute(
            "DELETE FROM unibet_prices WHERE captured_at < ?", (cutoff,)
        )
        prices_deleted = int(cursor.rowcount or 0)
    if deleted or prices_deleted:
        vacuum = sqlite3.connect(path)
        try:
            vacuum.execute("VACUUM")
        finally:
            vacuum.close()
    after = int(path.stat().st_size)
    return {
        "deleted": deleted,
        "unibet_prices_deleted": prices_deleted,
        "vacuumed": bool(deleted or prices_deleted),
        "bytes_before": before,
        "bytes_after": after,
    }


def store_quotes(frame: pd.DataFrame, ctx: Any) -> int:
    """Append a quote capture to ``value_quotes``; return rows inserted."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return 0
    fallback = (getattr(frame, "attrs", None) or {}).get("captured_at")
    rows: list[tuple[Any, ...]] = []
    for row in frame.itertuples(index=False):
        market_key = str(getattr(row, "market_key"))
        label = market_label(market_key, getattr(row, "line"))
        stamp, bucket = _stamp_and_bucket(getattr(row, "captured_at") or fallback)
        event_id = str(getattr(row, "event_id"))
        bookmaker = str(getattr(row, "bookmaker"))
        selection = str(getattr(row, "selection"))
        rows.append(
            (
                _key(event_id, bookmaker, label, selection, bucket),
                stamp,
                event_id,
                str(getattr(row, "sport_key")),
                _text(getattr(row, "league")),
                _text(getattr(row, "home")),
                _text(getattr(row, "away")),
                _text(getattr(row, "commence_time")),
                bookmaker,
                label,
                market_key,
                _number(getattr(row, "line")),
                selection,
                float(getattr(row, "price")),
            )
        )
    with _db(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_QUOTE_INSERT, rows)
        return int(conn.total_changes - before)


def store_unibet_prices(frame: pd.DataFrame, ctx: Any) -> int:
    """Append a Unibet price snapshot to ``unibet_prices``; return rows inserted.

    ``frame`` carries :data:`UNIBET_PRICE_COLUMNS` with ``selection`` holding
    the role (``home``, ``draw``, ``away``, ``over``, ``under``). The team names
    and kick-off are stored alongside the Kambi event id because they are the
    only keys the Kambi feed shares with the Odds API event the candidates are
    keyed on. A price of 1.0 or less is not a price and is dropped, and the
    capture hour is part of the idempotency key, so re-running a snapshot inside
    one hour inserts nothing.
    """
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return 0
    fallback = (getattr(frame, "attrs", None) or {}).get("captured_at")
    rows: list[tuple[Any, ...]] = []
    for row in frame.itertuples(index=False):
        price = _number(getattr(row, "price"))
        if price is None or price <= 1.0:
            continue
        stamp, bucket = _stamp_and_bucket(getattr(row, "captured_at") or fallback)
        event_id = str(getattr(row, "event_id"))
        market = str(getattr(row, "market"))
        line = _number(getattr(row, "line"))
        selection = str(getattr(row, "selection"))
        rows.append(
            (
                _key(event_id, market, line, selection, bucket),
                stamp,
                event_id,
                _text(getattr(row, "home", None)),
                _text(getattr(row, "away", None)),
                _text(getattr(row, "start_time", None)),
                market,
                line,
                selection,
                price,
            )
        )
    if not rows:
        return 0
    with _db(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_UNIBET_PRICE_INSERT, rows)
        return int(conn.total_changes - before)


def snapshot_unibet_prices(
    unibet_frame: pd.DataFrame, ctx: Any, *, max_hours: float = 6.0
) -> int:
    """Store Unibet's own 1X2 and totals prices for the imminent fixtures.

    Only events starting after ``captured_at`` and no more than ``max_hours``
    away are kept: a fixture three weeks out has no closing line worth tracking
    and a fixture already in play would record an in-play price as one. Every
    role of the market is stored, not just the roles a value bet happened to
    pick, because a de-vigged closing probability needs the whole market.

    The market label comes from :func:`market_label`, so a stored row lines up
    with ``value_candidates.market`` and with the totals line it belongs to.
    Each row also carries the team names and kick-off, because the Kambi event
    id is not the id the candidates are keyed on. Returns rows inserted.
    """
    if not isinstance(unibet_frame, pd.DataFrame) or unibet_frame.empty:
        return 0
    at = (
        _utc((getattr(unibet_frame, "attrs", None) or {}).get("captured_at"))
        or _now()
    )
    stamp = at.isoformat(timespec="seconds")
    start_of = pd.Timestamp(at)
    horizon = start_of + pd.Timedelta(hours=float(max_hours))
    rows: list[dict[str, Any]] = []
    for record, group in _iter_valid_markets(unibet_frame):
        market_key, label_line = _market_key(record["market"])
        if market_key not in {"h2h", "totals"}:
            continue
        start = _utc(record["start_time"])
        if start is None:
            continue
        starts = pd.Timestamp(start)
        if not (start_of < starts <= horizon):
            continue
        line: float | None = None
        if market_key == "totals":
            raw_line = record["line"]
            if raw_line is None or pd.isna(raw_line):
                line = label_line
            else:
                line = float(raw_line)
            if line is None:
                continue
        market = market_label(market_key, line)
        home, away = _split_event_name(record["event_name"])
        start_time = _text(record["start_time"])
        for row in group.itertuples(index=False):
            if str(getattr(row, "status", "")).strip().upper() != "OPEN":
                continue
            role = _ROLE_NAMES.get(
                str(getattr(row, "selection_type", "") or "").strip().upper()
            )
            if role is None:
                continue
            price = _number(getattr(row, "price"))
            if price is None or price <= 1.0:
                continue
            rows.append(
                {
                    "captured_at": stamp,
                    "event_id": str(record["event_id"]),
                    "home": home,
                    "away": away,
                    "start_time": start_time,
                    "market": market,
                    "line": line,
                    "selection": role,
                    "price": price,
                }
            )
    if not rows:
        return 0
    frame = pd.DataFrame(rows, columns=UNIBET_PRICE_COLUMNS)
    frame.attrs["captured_at"] = stamp
    return store_unibet_prices(frame, ctx)


def store_candidates(frame: pd.DataFrame, ctx: Any) -> int:
    """Append a candidate capture to ``value_candidates``; return rows inserted."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return 0
    fallback = (getattr(frame, "attrs", None) or {}).get("captured_at")
    rows: list[tuple[Any, ...]] = []
    for row in frame.itertuples(index=False):
        stamp, bucket = _stamp_and_bucket(getattr(row, "captured_at") or fallback)
        event_id = str(getattr(row, "event_id"))
        market = str(getattr(row, "market"))
        selection = str(getattr(row, "selection"))
        rows.append(
            (
                _key(event_id, market, selection, bucket),
                stamp,
                event_id,
                str(getattr(row, "sport")),
                _text(getattr(row, "competition")),
                _text(getattr(row, "home")),
                _text(getattr(row, "away")),
                _text(getattr(row, "start_time")),
                market,
                selection,
                float(getattr(row, "unibet_price")),
                float(getattr(row, "p_fair")),
                _number(getattr(row, "p_fair_alt", None)),
                _number(getattr(row, "sharp_gap", None)),
                float(getattr(row, "edge")),
                float(getattr(row, "margin")),
                _text(getattr(row, "margin_source", None)),
                float(getattr(row, "threshold")),
                int(bool(getattr(row, "is_value"))),
            )
        )
    with _db(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_CANDIDATE_INSERT, rows)
        inserted = int(conn.total_changes - before)
        if "sport_key" in frame.columns:
            pairs = frame[["competition", "sport_key"]].dropna().drop_duplicates()
            conn.executemany(
                "INSERT INTO competition_keys (competition, sport_key) VALUES (?, ?) "
                "ON CONFLICT(competition) DO UPDATE SET sport_key = excluded.sport_key",
                [(str(row.competition), str(row.sport_key)) for row in pairs.itertuples(index=False)],
            )
        return inserted


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _full_time_overrounds(unibet_frame: Any) -> pd.DataFrame:
    """Per-event 1X2 overround from a Kambi frame, fully OPEN and priced only."""
    columns = ["sport", "competition", "event_id", "overround"]
    rows: list[dict[str, Any]] = []
    for record, group in _iter_valid_markets(unibet_frame):
        if int(record["n_outcomes"]) != 3:
            continue
        if str(record["market"] or "").strip().casefold() != H2H_MARKET_LABEL:
            continue
        competition = _text(record["competition"])
        if competition is None:
            continue
        # Esports and simulated fixtures are listed under football with player
        # handles in the team name. They are not football and must never set a
        # threshold for it.
        if _is_simulated(competition, record.get("event_name")):
            continue
        prices = pd.to_numeric(group["price"], errors="coerce").to_numpy(
            dtype=float
        )
        rows.append(
            {
                "sport": str(record["sport"]),
                "competition": competition,
                "event_id": str(record["event_id"]),
                "overround": float(np.sum(1.0 / prices)),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def store_margins(unibet_frame: pd.DataFrame, ctx: Any) -> int:
    """Append one margin observation per competition; return rows inserted.

    The observation is the median 1X2 overround over the competition's events
    that are fully OPEN and priced, with the event count, so a later scan can
    tell a median of four events from a median of four hundred. It is keyed on
    ``(sport, competition, capture-hour)``, so the hour's first scan wins and
    none of this costs an Odds API credit. Markets with a suspended or missing
    outcome are excluded rather than summed.
    """
    observations = _full_time_overrounds(unibet_frame)
    if observations.empty:
        return 0
    at = (
        _utc((getattr(unibet_frame, "attrs", None) or {}).get("captured_at"))
        or _now()
    )
    stamp = at.isoformat(timespec="seconds")
    rows: list[tuple[Any, ...]] = []
    for (sport, competition), group in observations.groupby(
        ["sport", "competition"], sort=True
    ):
        rows.append(
            (
                stamp,
                str(sport),
                str(competition),
                int(group["event_id"].nunique()),
                float(np.median(group["overround"].to_numpy(dtype=float))),
            )
        )
    with _db(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_MARGIN_INSERT, rows)
        return int(conn.total_changes - before)


def margin_series(ctx: Any) -> pd.DataFrame:
    """Accumulated median overround and event count per competition.

    One row per ``(sport, competition)`` over every stored observation:
    ``median_overround`` is the median of the per-capture medians,
    ``events`` the sum of the events behind them, and ``margin`` the implied
    per-side figure ``(median_overround - 1) / 3``. This is the table to read
    before deciding whether a competition's sample is adequate.
    """
    frame = _read_table(ctx, "margins")
    if frame.empty:
        return pd.DataFrame(columns=MARGIN_COLUMNS)
    rows: list[dict[str, Any]] = []
    for (sport, competition), group in frame.groupby(
        ["sport", "competition"], sort=True
    ):
        overrounds = pd.to_numeric(
            group["overround"], errors="coerce"
        ).dropna().to_numpy(dtype=float)
        events = pd.to_numeric(group["events"], errors="coerce").fillna(0)
        median = float(np.median(overrounds)) if overrounds.size else math.nan
        rows.append(
            {
                "sport": str(sport),
                "competition": str(competition),
                "captures": int(len(group)),
                "events": int(events.sum()),
                "median_overround": median,
                "margin": (
                    (median - 1.0) / 3.0 if math.isfinite(median) else math.nan
                ),
            }
        )
    return pd.DataFrame(rows, columns=MARGIN_COLUMNS)


def measured_margins(
    ctx: Any, min_events: int = MIN_MARGIN_EVENTS
) -> dict[str, float]:
    """Measured per-side margin per competition with an adequate sample.

    A competition is included only once its accumulated event count reaches
    ``min_events``; below that the median is too noisy to replace the table and
    :func:`margin_for` keeps using :data:`DEFAULT_MARGINS`.
    """
    series = margin_series(ctx)
    if series.empty:
        return {}
    margins: dict[str, float] = {}
    for row in series.itertuples(index=False):
        if int(row.events) < int(min_events):
            continue
        if not math.isfinite(float(row.margin)):
            continue
        margins[str(row.competition)] = float(row.margin)
    return margins


def competition_sport_keys(ctx: Any) -> dict[str, str]:
    """Learned map from a Unibet competition name to its Odds API sport key.

    Read from the ``competition_keys`` table first, because it is written on every
    match and therefore survives the quote retention policy. The join over
    ``value_candidates`` and ``value_quotes`` is only a bootstrap for a fresh
    database.
    """
    stored = _read_table(ctx, "competition_keys")
    if not stored.empty and {"competition", "sport_key"}.issubset(stored.columns):
        return {
            str(row.competition): str(row.sport_key)
            for row in stored.dropna().itertuples(index=False)
        }
    candidates = _read_table(ctx, "value_candidates")
    quotes = _read_table(ctx, "value_quotes")
    if candidates.empty or quotes.empty:
        return {}
    if "sport_key" not in quotes.columns or "competition" not in candidates.columns:
        return {}
    pairs = quotes[["event_id", "sport_key"]].drop_duplicates(subset=["event_id"])
    joined = candidates[["competition", "event_id"]].merge(
        pairs, on="event_id", how="inner"
    ).dropna()
    if joined.empty:
        return {}
    return {
        str(competition): str(group["sport_key"].value_counts().index[0])
        for competition, group in joined.groupby("competition")
    }


def active_competitions(unibet_frame: Any, day: Any = None) -> set[str]:
    """Competition names with at least one fixture starting on ``day`` (UTC)."""
    events = _event_rows(unibet_frame)
    if events.empty:
        return set()
    start = pd.to_datetime(events["start_time"], utc=True, errors="coerce")
    target = pd.Timestamp(_utc(day) or _now()).normalize()
    keep = start.notna() & (start.dt.normalize() == target)
    return {str(value) for value in events.loc[keep, "competition"].dropna()}


def _event_meta(ctx: Any) -> pd.DataFrame:
    """``event_id -> sport_key, commence_time`` from the stored sharp quotes."""
    columns = ["sport_key", "commence_time"]
    quotes = _read_table(ctx, "value_quotes")
    if quotes.empty or "event_id" not in quotes.columns:
        return pd.DataFrame(columns=columns, index=pd.Index([], name="event_id"))
    quotes = quotes.dropna(subset=["event_id"]).copy()
    quotes["event_id"] = quotes["event_id"].astype(str)
    latest = quotes.sort_values("captured_at").drop_duplicates(
        subset=["event_id"], keep="last"
    )
    return latest.set_index("event_id")[columns]


def store_closes(
    frame: pd.DataFrame, ctx: Any, event_ids: Any = None, source: str = BOOK
) -> int:
    """Persist one book's closes from a quote frame; return rows inserted.

    ``frame`` is a :data:`paperlab.sharp.QUOTE_COLUMNS` frame, usually the
    result of :func:`paperlab.sharp.fetch_market_quotes`. Only rows whose
    ``bookmaker`` is ``source`` are kept, keyed by the UTC capture hour so a
    re-run inside one hour inserts nothing; the book is part of the dedup key,
    so two books can hold a close for the same selection. ``event_ids`` limits
    the write to the events the closing window actually targeted, so a price
    fetched for one bet is never mistaken for a later bet's close.
    """
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return 0
    if "bookmaker" not in frame.columns:
        return 0
    frame = frame[frame["bookmaker"].astype(str).str.casefold() == source]
    if frame.empty:
        return 0
    if event_ids is not None:
        wanted = {str(value) for value in event_ids}
        frame = frame[frame["event_id"].astype(str).isin(wanted)]
        if frame.empty:
            return 0
    fallback = (getattr(frame, "attrs", None) or {}).get("captured_at")
    rows: list[tuple[Any, ...]] = []
    for row in frame.itertuples(index=False):
        market_key = str(getattr(row, "market_key"))
        label = market_label(market_key, getattr(row, "line"))
        stamp, bucket = _stamp_and_bucket(getattr(row, "captured_at") or fallback)
        event_id = str(getattr(row, "event_id"))
        selection = str(getattr(row, "selection"))
        rows.append(
            (
                _key(event_id, label, selection, source, bucket),
                event_id,
                label,
                _number(getattr(row, "line")),
                selection,
                float(getattr(row, "price")),
                stamp,
                source,
            )
        )
    with _db(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_CLOSE_INSERT, rows)
        return int(conn.total_changes - before)


def _selection_role(
    market_key: str, selection: Any, home: Any, away: Any
) -> str | None:
    text = " ".join(str(selection or "").split())
    if market_key == "h2h":
        if text.casefold() in {"draw", "tie"}:
            return "draw"
        if _score(text, str(home or "")) >= NAME_THRESHOLD:
            return "home"
        if _score(text, str(away or "")) >= NAME_THRESHOLD:
            return "away"
        return None
    lowered = text.casefold()
    if lowered.startswith("over"):
        return "over"
    if lowered.startswith("under"):
        return "under"
    return None


def _match_unibet_events(
    events: pd.DataFrame, targets: pd.DataFrame
) -> dict[str, str]:
    """``target event_id -> Unibet event_id`` on the same day and fuzzy names."""
    by_day: dict[pd.Timestamp, list[Any]] = {}
    for row in targets.itertuples(index=False):
        day = _day(row.start_time)
        if day is not None:
            by_day.setdefault(day, []).append(row)
    matches: dict[str, str] = {}
    for event in events.itertuples(index=False):
        day = _day(event.start_time)
        best: tuple[float, str] | None = None
        for row in by_day.get(day, []) if day is not None else []:
            score, _ = _orientation(
                event.home, event.away, str(row.home), str(row.away), event.sport
            )
            if best is None or score > best[0]:
                best = (score, str(row.event_id))
        if best is not None and best[0] >= NAME_THRESHOLD:
            matches[best[1]] = str(event.event_id)
    return matches


def unibet_closes(
    unibet_frame: pd.DataFrame,
    targets: pd.DataFrame,
    *,
    captured_at: datetime | str | None = None,
) -> pd.DataFrame:
    """Unibet's own price for each targeted value bet, as a quote frame.

    ``targets`` is the :func:`close_events` frame. Its team names come from the
    Kambi capture, so the event is matched on the same UTC day and fuzzy names,
    and the selection by the role Kambi publishes (``OT_ONE``/``OT_CROSS``/
    ``OT_TWO``, ``OT_OVER``/``OT_UNDER``). A selection with no open Unibet
    price, or with two prices for one role, is left out rather than filled from
    another book.
    """
    columns = list(QUOTE_COLUMNS)
    if not isinstance(unibet_frame, pd.DataFrame) or unibet_frame.empty:
        return pd.DataFrame(columns=columns)
    if not isinstance(targets, pd.DataFrame) or targets.empty:
        return pd.DataFrame(columns=columns)
    at = (
        _utc(captured_at)
        or _utc((getattr(unibet_frame, "attrs", None) or {}).get("captured_at"))
        or _now()
    )
    stamp = at.isoformat(timespec="seconds")
    events = _event_rows(unibet_frame)
    if events.empty:
        return pd.DataFrame(columns=columns)
    wanted = targets.drop_duplicates(subset=["event_id"])
    matched = _match_unibet_events(events, wanted)
    rows_targeted = targets.drop_duplicates(
        subset=["event_id", "market", "selection"]
    )
    prices: dict[tuple[str, str, str], set[float]] = {}
    for record, group in _iter_valid_markets(unibet_frame):
        market_key, _ = _market_key(record["market"])
        if market_key is None:
            continue
        for row in group.itertuples(index=False):
            role = _ROLE_NAMES.get(str(row.selection_type or "").strip().upper())
            if role is None:
                continue
            key = (str(record["event_id"]), market_key, role)
            prices.setdefault(key, set()).add(float(row.price))
    rows: list[dict[str, Any]] = []
    for target in rows_targeted.itertuples(index=False):
        event_id = matched.get(str(target.event_id))
        market_key, line = _market_key(target.market)
        if event_id is None or market_key is None:
            continue
        role = _selection_role(
            market_key, target.selection, target.home, target.away
        )
        if role is None:
            continue
        found = prices.get((event_id, market_key, role))
        if not found or len(found) > 1:
            continue
        rows.append(
            {
                "event_id": str(target.event_id),
                "sport_key": _text(target.sport_key),
                "league": None,
                "home": _text(target.home),
                "away": _text(target.away),
                "commence_time": _text(target.start_time),
                "bookmaker": UNIBET_BOOK,
                "market_key": market_key,
                "line": line,
                "selection": str(target.selection),
                "price": float(next(iter(found))),
                "captured_at": stamp,
            }
        )
    if not rows:
        return pd.DataFrame(columns=columns)
    frame = pd.DataFrame(rows, columns=columns)
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    frame["line"] = pd.to_numeric(frame["line"], errors="coerce")
    frame = frame[frame["price"] > 1.0].reset_index(drop=True)
    frame.attrs["captured_at"] = stamp
    return frame


def close_events(
    ctx: Any, *, min_minutes: int = 30, max_minutes: int = 70
) -> pd.DataFrame:
    """Value candidates in the closing window with no close stored yet.

    A candidate qualifies when its kick-off is between ``min_minutes`` and
    ``max_minutes`` away and no close is stored for its
    ``(event_id, market, selection)``. The frame carries ``sport_key`` so a
    closing scan can fetch one request per competition.
    """
    columns = list(CANDIDATE_COLUMNS) + ["sport_key"]
    candidates = _read_table(ctx, "value_candidates")
    if candidates.empty or "is_value" not in candidates.columns:
        return pd.DataFrame(columns=columns)
    candidates = candidates[candidates["is_value"].astype(bool)].copy()
    if candidates.empty:
        return pd.DataFrame(columns=columns)
    start = pd.to_datetime(candidates["start_time"], utc=True, errors="coerce")
    now = pd.Timestamp(_now())
    window = start.between(
        now + pd.Timedelta(minutes=int(min_minutes)),
        now + pd.Timedelta(minutes=int(max_minutes)),
    )
    candidates = candidates[window.fillna(False)]
    if candidates.empty:
        return pd.DataFrame(columns=columns)
    closed = _read_table(ctx, "closes")
    if not closed.empty:
        closed_keys = {
            (str(event_id), str(market), str(selection))
            for event_id, market, selection in zip(
                closed["event_id"], closed["market"], closed["selection"]
            )
        }
        pending = [
            (str(event_id), str(market), str(selection)) not in closed_keys
            for event_id, market, selection in zip(
                candidates["event_id"],
                candidates["market"],
                candidates["selection"],
            )
        ]
        candidates = candidates[pending]
    if candidates.empty:
        return pd.DataFrame(columns=columns)
    meta = _event_meta(ctx)
    if meta.empty:
        candidates["sport_key"] = None
    else:
        candidates["sport_key"] = candidates["event_id"].astype(str).map(
            meta["sport_key"]
        )
    return candidates.reset_index(drop=True)


def close_targets(
    ctx: Any, *, min_minutes: int = 30, max_minutes: int = 70
) -> list[str]:
    """Sport keys holding a value bet that needs a closing capture.

    Returning sport keys rather than events is what makes one closing scan cost
    one credit per competition instead of every competition.
    """
    candidates = close_events(
        ctx, min_minutes=min_minutes, max_minutes=max_minutes
    )
    if candidates.empty:
        return []
    keys: list[str] = []
    for value in candidates["sport_key"].dropna():
        sport_key = str(value)
        if sport_key and sport_key not in keys:
            keys.append(sport_key)
    return keys


def _read_table(ctx: Any, table: str) -> pd.DataFrame:
    path = scan_db_path(ctx)
    if not path.exists():
        return pd.DataFrame()
    with sqlite3.connect(path) as conn:
        found = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        if found is None:
            return pd.DataFrame()
        return pd.read_sql_query(f"SELECT * FROM {table}", conn)


def last_capture(ctx: Any) -> datetime | None:
    """Timestamp of the most recent stored quote, or ``None``."""
    frame = _read_table(ctx, "value_quotes")
    if frame.empty or "captured_at" not in frame:
        return None
    stamps = pd.to_datetime(
        frame["captured_at"], utc=True, errors="coerce"
    ).dropna()
    if stamps.empty:
        return None
    return stamps.max().to_pydatetime()


def _cutoffs(frame: pd.DataFrame, before: Any) -> pd.Series:
    if isinstance(before, Mapping):
        cutoffs = pd.Series(
            {
                str(key): pd.to_datetime(value, utc=True, errors="coerce")
                for key, value in before.items()
            }
        )
        return frame["event_id"].astype(str).map(cutoffs)
    if before is None:
        return pd.to_datetime(frame["commence_time"], utc=True, errors="coerce")
    return pd.to_datetime(before, utc=True, errors="coerce")


def _stored_closes(ctx: Any, before: Any, source: str = BOOK) -> pd.DataFrame:
    frame = _read_table(ctx, "closes")
    if frame.empty:
        return pd.DataFrame(columns=CLOSE_COLUMNS)
    frame = frame.copy()
    frame["event_id"] = frame["event_id"].astype(str)
    if "source" not in frame.columns:
        frame["source"] = BOOK
    frame = frame[frame["source"].astype(str).str.casefold() == source]
    if frame.empty:
        return pd.DataFrame(columns=CLOSE_COLUMNS)
    meta = _event_meta(ctx)
    for column in ("commence_time", "sport_key"):
        if not meta.empty:
            frame[column] = frame["event_id"].map(meta[column])
        else:
            frame[column] = None
    frame["captured_at_dt"] = pd.to_datetime(
        frame["captured_at"], utc=True, errors="coerce"
    )
    frame["cutoff"] = _cutoffs(frame, before)
    frame = frame[
        frame["cutoff"].notna()
        & frame["captured_at_dt"].notna()
        & (frame["captured_at_dt"] < frame["cutoff"])
    ]
    if frame.empty:
        return pd.DataFrame(columns=CLOSE_COLUMNS)
    frame = frame.sort_values("captured_at_dt").drop_duplicates(
        subset=["event_id", "market", "selection"], keep="last"
    )
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    return frame[CLOSE_COLUMNS].reset_index(drop=True)


def _quote_closes(ctx: Any, before: Any) -> pd.DataFrame:
    frame = _read_table(ctx, "value_quotes")
    if frame.empty:
        return pd.DataFrame(columns=CLOSE_COLUMNS)
    frame = frame[frame["bookmaker"].astype(str).str.casefold() == BOOK].copy()
    if frame.empty:
        return pd.DataFrame(columns=CLOSE_COLUMNS)
    frame["captured_at_dt"] = pd.to_datetime(
        frame["captured_at"], utc=True, errors="coerce"
    )
    frame["cutoff"] = _cutoffs(frame, before)
    frame = frame[
        frame["cutoff"].notna()
        & frame["captured_at_dt"].notna()
        & (frame["captured_at_dt"] < frame["cutoff"])
    ]
    if frame.empty:
        return pd.DataFrame(columns=CLOSE_COLUMNS)
    frame = frame.sort_values("captured_at_dt").drop_duplicates(
        subset=["event_id", "market", "selection"], keep="last"
    )
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    return frame[CLOSE_COLUMNS].reset_index(drop=True)


def last_run(ctx: Any, kind: str) -> datetime | None:
    """Timestamp of the most recent capture of one kind, or ``None``."""
    frame = _read_table(ctx, "captures")
    if frame.empty or "kind" not in frame.columns or "captured_at" not in frame.columns:
        return None
    frame = frame[frame["kind"].astype(str) == str(kind)]
    if frame.empty:
        return None
    stamps = pd.to_datetime(
        frame["captured_at"], utc=True, errors="coerce"
    ).dropna()
    if stamps.empty:
        return None
    return stamps.max().to_pydatetime()


def closing_price(
    ctx: Any,
    before: datetime | str | Mapping[str, Any] | None = None,
) -> pd.DataFrame:
    """The last Pinnacle price per ``(event_id, market, selection)``.

    A pristine close stored in ``closes`` by a scan inside the closing window
    wins; when no close was captured, the last ``value_quotes`` row before the
    cutoff is used instead, which is what an ordinary scan has to offer. Only
    Pinnacle rows are read; the soft book's closes are served by
    :func:`unibet_closing_price`.

    ``before`` is a single cutoff, or a mapping ``event_id -> kick-off`` for a
    per-match close. ``None`` uses each row's own ``commence_time``. Rows at or
    after the cutoff are ignored, so an in-play capture can never be mistaken
    for the close.
    """
    stored = _stored_closes(ctx, before)
    quoted = _quote_closes(ctx, before)
    if stored.empty:
        return quoted
    if quoted.empty:
        return stored
    combined = pd.concat([stored, quoted], ignore_index=True)
    combined = combined.drop_duplicates(
        subset=["event_id", "market", "selection"], keep="first"
    )
    return combined.reset_index(drop=True)


def unibet_closing_price(
    ctx: Any,
    before: datetime | str | Mapping[str, Any] | None = None,
) -> pd.DataFrame:
    """The last Unibet price per ``(event_id, market, selection)``.

    Only closes captured inside the closing window count: an ordinary scan
    stores no Unibet price, and a price captured hours earlier is not a closing
    line. A bet without one is left unmatched here, which is what makes
    ``clv_price`` missing rather than borrowed from the sharp book.
    """
    return _stored_closes(ctx, before, source=UNIBET_BOOK)


def close_market_keys(frame: pd.DataFrame) -> list[str]:
    """The Odds API markets the value bets in a closing frame actually need.

    ``h2h`` and ``totals`` in that order, so a window holding only 1X2 bets
    costs one credit per competition instead of two.
    """
    columns = getattr(frame, "columns", [])
    if "market" not in columns:
        return []
    keys: set[str] = set()
    for value in frame["market"].dropna():
        market_key, _ = _market_key(value)
        if market_key is not None:
            keys.add(market_key)
    return [key for key in ("h2h", "totals") if key in keys]


def unique_value_bets(frame: pd.DataFrame) -> pd.DataFrame:
    """One bet per selection: the first capture that flagged it as value.

    Consecutive scans see the same mispricing for hours. Counting each capture
    would inflate the sample and correlate the outcomes, so the bet is the first
    time the selection qualified, at the price available then.
    """
    if frame.empty:
        return frame
    ordered = frame.copy()
    if "captured_at" in ordered.columns:
        ordered["_captured"] = pd.to_datetime(
            ordered["captured_at"], utc=True, errors="coerce"
        )
        ordered = ordered.sort_values("_captured", kind="stable")
    keys = [column for column in ("event_id", "market", "selection") if column in ordered]
    if not keys:
        return frame
    ordered = ordered.drop_duplicates(subset=keys, keep="first")
    return ordered.drop(columns=[c for c in ("_captured",) if c in ordered]).reset_index(
        drop=True
    )


def pending_settlement(ctx: Any) -> pd.DataFrame:
    """Value candidates in the past with no settlement recorded.

    The frame keeps the candidate columns and adds ``sport_key`` from the
    stored sharp quotes, which is what a score fetch needs.
    """
    candidates = _read_table(ctx, "value_candidates")
    if candidates.empty:
        return candidates
    if "is_value" in candidates.columns:
        candidates = candidates[candidates["is_value"].astype(bool)]
    if "result" in candidates.columns:
        candidates = candidates[candidates["result"].isna()]
    candidates = candidates.copy()
    start = pd.to_datetime(candidates["start_time"], utc=True, errors="coerce")
    candidates = candidates[start.notna() & (start < pd.Timestamp(_now()))]
    if candidates.empty:
        return candidates.reset_index(drop=True)
    candidates = unique_value_bets(candidates)
    meta = _event_meta(ctx)
    if meta.empty:
        candidates["sport_key"] = None
    else:
        candidates["sport_key"] = candidates["event_id"].astype(str).map(
            meta["sport_key"]
        )
    return candidates.reset_index(drop=True)


def _team(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _settle_h2h(
    selection: Any, home: str, away: str, home_score: int, away_score: int
) -> str | None:
    name = _team(selection)
    if name in {"draw", "tie"}:
        return "won" if home_score == away_score else "lost"
    if name == _team(home):
        return "won" if home_score > away_score else "lost"
    if name == _team(away):
        return "won" if away_score > home_score else "lost"
    return None


def _settle_totals(selection: Any, line: float, total: int) -> str | None:
    name = _team(selection)
    if math.isclose(total, line):
        return "push"
    if name.startswith("over"):
        return "won" if total > line else "lost"
    if name.startswith("under"):
        return "won" if total < line else "lost"
    return None


def settle_from_scores(scores: Any, ctx: Any) -> int:
    """Settle pending value bets against completed match scores; return count.

    ``scores`` is the list produced by :func:`paperlab.sharp.fetch_scores`, or a
    :class:`paperlab.sharp.ScoreResult`. Events that are not completed or have
    no published score are left pending. A totals total equal to the line is a
    push: stake returned, profit zero.
    """
    pending = pending_settlement(ctx)
    if pending.empty:
        return 0
    entries = getattr(scores, "scores", scores) or []
    by_event: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        event_id = str(entry.get("event_id") or "").strip()
        if event_id:
            by_event[event_id] = entry
    settled_at = _now().isoformat(timespec="seconds")
    rows: list[tuple[Any, ...]] = []
    for row in pending.itertuples(index=False):
        entry = by_event.get(str(row.event_id))
        if entry is None or not bool(entry.get("completed")):
            continue
        home_score = entry.get("home_score")
        away_score = entry.get("away_score")
        if home_score is None or away_score is None:
            continue
        market = str(row.market)
        if market == "h2h":
            result = _settle_h2h(
                row.selection,
                str(entry.get("home") or ""),
                str(entry.get("away") or ""),
                int(home_score),
                int(away_score),
            )
        elif market.startswith("totals"):
            line = _label_line(market)
            result = (
                None
                if line is None
                else _settle_totals(
                    row.selection, line, int(home_score) + int(away_score)
                )
            )
        else:
            result = None
        if result is None:
            continue
        price = float(row.unibet_price)
        payout = 1.0 if result == "push" else (price if result == "won" else 0.0)
        rows.append(
            {
                "result": result,
                "settled_at": settled_at,
                "event_id": str(row.event_id),
                "market": market,
                "selection": str(row.selection),
                "_payout": payout,
            }
        )
    if not rows:
        return 0
    statements = [
        {
            "result": row["result"],
            "settled_at": row["settled_at"],
            "event_id": row["event_id"],
            "market": row["market"],
            "selection": row["selection"],
        }
        for row in rows
    ]
    with _db(ctx) as conn:
        conn.executemany(
            """
            UPDATE value_candidates
            SET result = :result,
                payout = CASE WHEN :result = 'push' THEN 1.0
                              WHEN :result = 'won' THEN unibet_price
                              ELSE 0.0 END,
                profit = (CASE WHEN :result = 'push' THEN 1.0
                               WHEN :result = 'won' THEN unibet_price
                               ELSE 0.0 END) - 1.0,
                settled_at = :settled_at
            WHERE event_id = :event_id
              AND market = :market
              AND selection = :selection
            """,
            statements,
        )
    return len(rows)


def store_capture(
    ctx: Any,
    kind: str,
    sport_keys: Any,
    markets: str | None,
    credits_spent: int,
    credits_remaining: int | None,
) -> int:
    """Record one metered capture and its remaining quota; return rows written."""
    if isinstance(sport_keys, str):
        keys = sport_keys
    else:
        keys = ",".join(str(value) for value in (sport_keys or []))
    stamp = _now().isoformat(timespec="seconds")
    with _db(ctx) as conn:
        conn.execute(
            """
            INSERT INTO captures (
                captured_at, kind, sport_keys, markets, credits_spent,
                credits_remaining
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                stamp,
                str(kind),
                keys,
                str(markets or ""),
                int(credits_spent),
                None if credits_remaining is None else int(credits_remaining),
            ),
        )
    return 1


def credit_summary(ctx: Any, days: int = 30) -> dict[str, Any]:
    """Credits spent per capture kind over ``days``, and the latest remaining."""
    window = int(days)
    empty = {
        "days": window,
        "captures": 0,
        "spent": {},
        "spent_total": 0,
        "remaining": None,
    }
    frame = _read_table(ctx, "captures")
    if frame.empty:
        return empty
    stamps = pd.to_datetime(frame["captured_at"], utc=True, errors="coerce")
    cutoff = pd.Timestamp(_now()) - pd.Timedelta(days=window)
    frame = frame[stamps.notna() & (stamps >= cutoff)].copy()
    if frame.empty:
        return empty
    frame["stamp"] = stamps[frame.index]
    spent = pd.to_numeric(frame["credits_spent"], errors="coerce").fillna(0)
    per_kind = spent.groupby(frame["kind"].astype(str)).sum()
    remaining = pd.to_numeric(
        frame["credits_remaining"], errors="coerce"
    )
    frame["remaining"] = remaining
    latest = frame.dropna(subset=["remaining"]).sort_values(["stamp", "id"])
    return {
        "days": window,
        "captures": int(len(frame)),
        "spent": {str(kind): int(amount) for kind, amount in per_kind.items()},
        "spent_total": int(spent.sum()),
        "remaining": (
            int(latest["remaining"].iloc[-1]) if not latest.empty else None
        ),
    }


def _closing_probabilities(closes: pd.DataFrame) -> pd.DataFrame:
    columns = ["event_id", "market", "selection", "p_close"]
    if closes is None or closes.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for (event_id, market), group in closes.groupby(
        ["event_id", "market"], sort=False
    ):
        snapshots = {
            str(stamp): snapshot.drop_duplicates(subset=["selection"])
            for stamp, snapshot in group.groupby("captured_at", sort=False)
        }
        if not snapshots:
            continue
        size = max(len(snapshot) for snapshot in snapshots.values())
        latest = snapshots[max(snapshots)]
        if len(latest) < 2 or len(latest) < size:
            continue
        probabilities = devig_power(
            [float(value) for value in latest["price"]]
        )
        if probabilities is None:
            continue
        for selection, probability in zip(latest["selection"], probabilities):
            rows.append(
                {
                    "event_id": event_id,
                    "market": market,
                    "selection": selection,
                    "p_close": float(probability),
                }
            )
    return pd.DataFrame(rows, columns=columns)


def _mean_ci(frame: pd.DataFrame, column: str) -> dict[str, Any]:
    """Mean and 95% t-interval, clustered so one event counts once."""
    if column not in frame:
        return {"n": 0, "events": 0, "mean": None, "ci": None}
    usable = frame.dropna(subset=[column]).copy()
    if usable.empty:
        return {"n": 0, "events": 0, "mean": None, "ci": None}
    usable[column] = pd.to_numeric(usable[column], errors="coerce")
    usable = usable.dropna(subset=[column])
    if usable.empty:
        return {"n": 0, "events": 0, "mean": None, "ci": None}
    per_event = usable.groupby("event_id")[column].mean().astype(float)
    count = len(per_event)
    mean = float(per_event.mean())
    ci: list[float] | None = None
    if count >= 2:
        half = float(
            stats.t.ppf(0.975, count - 1)
            * per_event.std(ddof=1)
            / math.sqrt(count)
        )
        ci = [mean - half, mean + half]
    return {
        "n": int(len(usable)),
        "events": int(count),
        "mean": mean,
        "ci": ci,
    }


def _candidate_roles(candidates: pd.DataFrame) -> pd.Series:
    """Role (``home``/``draw``/``away``/``over``/``under``) of each candidate."""
    roles: list[str | None] = []
    for row in candidates.itertuples(index=False):
        market_key, _ = _market_key(getattr(row, "market"))
        roles.append(
            None
            if market_key is None
            else _selection_role(
                market_key,
                getattr(row, "selection"),
                getattr(row, "home", None),
                getattr(row, "away", None),
            )
        )
    return pd.Series(roles, index=candidates.index, dtype="object")


#: Trailing markers that distinguish a women's, youth or B team inside a name
#: both feeds otherwise spell the same way.
_TEAM_MARKERS = frozenset({"w", "women", "b", "youth"})
_NAME_PUNCTUATION = " \t.,;:!?-'\"\u2013\u2014"


def _marker_token(token: str) -> bool:
    text = token.strip().casefold()
    return text in _TEAM_MARKERS or re.fullmatch(r"u\d{1,2}", text) is not None


def _normalise_team(name: Any) -> str:
    """A team name reduced to what both feeds must agree on.

    Casefolded and whitespace-collapsed, with trailing punctuation and any
    trailing women's/youth marker removed: ``Crystal Palace (W)``,
    ``Crystal Palace W`` and ``Crystal Palace (U21)`` all reduce to
    ``crystal palace``. Nothing else is removed, so two different teams never
    collide on a word that merely looks like a marker.
    """
    text = " ".join(str(name or "").casefold().split())
    while True:
        reduced = text.rstrip(_NAME_PUNCTUATION)
        bracketed = re.search(r"\(([^()]+)\)$", reduced)
        if bracketed is not None and _marker_token(bracketed.group(1)):
            reduced = reduced[: bracketed.start()].rstrip(_NAME_PUNCTUATION)
        else:
            bare = re.fullmatch(r"(.+?)\s+(\S+)", reduced)
            if bare is not None and _marker_token(bare.group(2)):
                reduced = bare.group(1).rstrip(_NAME_PUNCTUATION)
        if reduced == text:
            return reduced
        text = reduced


def _identity_key(
    start_time: Any, home: Any, away: Any
) -> tuple[pd.Timestamp, str, str] | None:
    """Kick-off truncated to the minute plus both normalised team names."""
    kickoff = pd.to_datetime(start_time, utc=True, errors="coerce")
    if kickoff is None or pd.isna(kickoff):
        return None
    return (kickoff.floor("min"), _normalise_team(home), _normalise_team(away))


def _stored_event_matches(
    prices: pd.DataFrame, candidates: pd.DataFrame
) -> dict[str, str]:
    """``candidate event_id -> stored Unibet event_id`` on exact identity.

    ``unibet_prices`` is written from the Kambi feed while ``value_candidates``
    carries the Odds API event id, so the two are separate namespaces and the
    ids cannot be joined directly. Both tables come from the same Kambi list
    view, so the same fixture carries the same kick-off and the same names; the
    key is the kick-off truncated to the minute plus both normalised team names.
    A key shared by more than one stored event is ambiguous, so the candidate is
    left unmatched rather than paired with whichever event came first.
    """
    keys = ["event_id", "home", "away", "start_time"]
    events = prices[keys].drop_duplicates(subset=["event_id"])
    by_key: dict[tuple[pd.Timestamp, str, str], set[str]] = {}
    for event in events.itertuples(index=False):
        key = _identity_key(event.start_time, event.home, event.away)
        if key is not None:
            by_key.setdefault(key, set()).add(str(event.event_id))
    matches: dict[str, str] = {}
    for row in candidates.drop_duplicates(subset=["event_id"]).itertuples(
        index=False
    ):
        key = _identity_key(row.start_time, row.home, row.away)
        if key is None:
            continue
        found = by_key.get(key)
        if found is not None and len(found) == 1:
            matches[str(row.event_id)] = next(iter(found))
    return matches


def _close_role_probabilities(prices: pd.DataFrame) -> pd.DataFrame:
    """``p_close`` per role at each complete stored Unibet snapshot.

    The market's size is the largest number of distinct roles any snapshot of
    that event and market holds, so a snapshot whose draw was suspended is not
    de-vigged as a two-way market. A snapshot that does not cover the whole
    market yields no probabilities at all rather than a distorted one.
    """
    columns = ["event_id", "market", "captured_at", "selection", "p_close"]
    if prices is None or prices.empty:
        return pd.DataFrame(columns=columns)
    rows: list[dict[str, Any]] = []
    for (event_id, market), group in prices.groupby(
        ["event_id", "market"], sort=False
    ):
        snapshots = {
            str(stamp): snapshot.drop_duplicates(subset=["selection"])
            for stamp, snapshot in group.groupby("captured_at", sort=False)
        }
        if not snapshots:
            continue
        size = max(len(snapshot) for snapshot in snapshots.values())
        if size < 2:
            continue
        for stamp, snapshot in snapshots.items():
            if len(snapshot) < size:
                continue
            probabilities = devig_power(
                [float(value) for value in snapshot["price"]],
                method="proportional",
            )
            if probabilities is None:
                continue
            for role, probability in zip(snapshot["selection"], probabilities):
                rows.append(
                    {
                        "event_id": str(event_id),
                        "market": str(market),
                        "captured_at": stamp,
                        "selection": str(role),
                        "p_close": float(probability),
                    }
                )
    return pd.DataFrame(rows, columns=columns)


def candidate_clv(ctx: Any) -> pd.DataFrame:
    """Closing-line value for every candidate with a usable Unibet close.

    The stored event is matched to the candidate on the same kick-off minute and
    the same normalised team names, never on ``event_id``: ``unibet_prices`` is
    keyed by the Kambi id and ``value_candidates`` by the Odds API id. A key
    shared by several stored events is ambiguous and matches nothing. The close
    is then the latest
    ``unibet_prices`` row of that event for the candidate's role captured after
    the candidate itself and before kick-off, so an earlier snapshot never
    stands in for a close and an in-play price is never used.
    ``clv_price`` is ``entry / close - 1`` at the book actually bet at (entry
    price over that book's closing price, the pre-registered orientation), while
    ``clv_prob`` is ``p_close - 1 / entry`` with ``p_close`` de-vigged
    proportionally from that same snapshot; a snapshot missing a role of the
    market carries no de-vigged probability and leaves ``clv_prob`` NaN.

    Candidates without a close are absent from the frame, so coverage must be
    read from :func:`candidate_clv_summary` rather than from a row count here.
    """
    columns = [
        "dedup_key",
        "event_id",
        "competition",
        "market",
        "selection",
        "start_time",
        "entry",
        "close",
        "close_at",
        "clv_price",
        "clv_prob",
    ]
    candidates = _read_table(ctx, "value_candidates")
    prices = _read_table(ctx, "unibet_prices")
    if candidates.empty or prices.empty:
        return pd.DataFrame(columns=columns)
    candidates = candidates.copy()
    candidates["event_id"] = candidates["event_id"].astype(str)
    candidates["market"] = candidates["market"].astype(str)
    candidates["role"] = _candidate_roles(candidates)
    candidates = candidates[candidates["role"].notna()]
    if candidates.empty:
        return pd.DataFrame(columns=columns)

    prices = prices.copy()
    prices["event_id"] = prices["event_id"].astype(str)
    prices["market"] = prices["market"].astype(str)
    prices["price"] = pd.to_numeric(prices["price"], errors="coerce")
    prices = prices[prices["price"] > 1.0]
    prices["captured_dt"] = pd.to_datetime(
        prices["captured_at"], utc=True, errors="coerce"
    )
    prices = prices.dropna(subset=["price", "captured_dt"])
    if prices.empty:
        return pd.DataFrame(columns=columns)

    candidates["unibet_event_id"] = candidates["event_id"].map(
        _stored_event_matches(prices, candidates)
    )
    candidates = candidates[candidates["unibet_event_id"].notna()]
    if candidates.empty:
        return pd.DataFrame(columns=columns)

    quotes = prices.rename(
        columns={
            "event_id": "unibet_event_id",
            "selection": "role",
            "price": "close",
            "captured_at": "close_at",
        }
    )[
        ["unibet_event_id", "market", "role", "close_at", "close", "captured_dt"]
    ]
    merged = candidates.merge(
        quotes, on=["unibet_event_id", "market", "role"], how="inner"
    )
    if merged.empty:
        return pd.DataFrame(columns=columns)
    merged["start_dt"] = pd.to_datetime(
        merged["start_time"], utc=True, errors="coerce"
    )
    merged["entry_dt"] = pd.to_datetime(
        merged["captured_at"], utc=True, errors="coerce"
    )
    merged = merged[
        merged["start_dt"].notna()
        & (merged["captured_dt"] < merged["start_dt"])
        & (merged["captured_dt"] > merged["entry_dt"])
    ]
    if merged.empty:
        return pd.DataFrame(columns=columns)
    merged = merged.sort_values("captured_dt", kind="stable").drop_duplicates(
        subset=["dedup_key"], keep="last"
    )
    merged = merged.merge(
        _close_role_probabilities(prices).rename(
            columns={
                "event_id": "unibet_event_id",
                "selection": "role",
                "captured_at": "close_at",
            }
        ),
        on=["unibet_event_id", "market", "role", "close_at"],
        how="left",
    )
    merged["entry"] = pd.to_numeric(merged["unibet_price"], errors="coerce")
    # Pre-registered orientation: entry price over closing price. Positive means
    # the price taken was better than the price the same book closed at. (The
    # reciprocal, close / entry - 1, reads the same movement with the opposite
    # sign and is what this line used to compute.)
    merged["clv_price"] = merged["entry"] / merged["close"].where(
        merged["close"] > 0
    ) - 1.0
    merged["clv_prob"] = merged["p_close"] - 1.0 / merged["entry"]
    return merged[columns].reset_index(drop=True)


def _closable_candidates(ctx: Any) -> pd.DataFrame:
    """Candidates whose kick-off is strictly after the first stored Unibet price.

    A candidate that had already kicked off before ``unibet_prices`` existed can
    never acquire a close, however long the run continues, so it is excluded
    from the coverage denominator rather than counted as a permanent failure.
    The table is kept whole for context.
    """
    candidates = _read_table(ctx, "value_candidates")
    prices = _read_table(ctx, "unibet_prices")
    if candidates.empty or prices.empty or "start_time" not in candidates:
        return candidates.iloc[0:0]
    first = pd.to_datetime(prices["captured_at"], utc=True, errors="coerce").min()
    if pd.isna(first):
        return candidates.iloc[0:0]
    start = pd.to_datetime(candidates["start_time"], utc=True, errors="coerce")
    return candidates[start.notna() & (start > first)]


def candidate_clv_summary(ctx: Any) -> dict[str, Any]:
    """Closing-line value over every candidate, and how much of it was priced.

    ``coverage`` is the matched count over the candidates that could ever have a
    close, not over every stored row: a candidate whose kick-off preceded the
    first ``unibet_prices`` capture can never be matched, and scoring it would
    cap coverage at whatever share of the history predates the snapshot table.
    A closable candidate without a close is still the failure this measurement
    has to make visible, so it stays in the denominator while being absent from
    the matched frame. ``candidates`` is the raw table size, kept for context;
    ``eligible`` is the denominator and is zero when no snapshot exists, which
    reports coverage 0.0. The intervals come from :func:`_mean_ci`, so several
    candidates on one fixture count once.
    """
    frame = candidate_clv(ctx)
    total = int(len(_read_table(ctx, "value_candidates")))
    eligible = int(len(_closable_candidates(ctx)))

    def interval(column: str) -> dict[str, Any]:
        estimate = _mean_ci(frame, column)
        bounds = estimate["ci"]
        return {
            "mean": estimate["mean"],
            "n": estimate["n"],
            "ci_low": None if bounds is None else float(bounds[0]),
            "ci_high": None if bounds is None else float(bounds[1]),
        }

    by_competition: list[dict[str, Any]] = []
    if not frame.empty:
        labels = frame["competition"].fillna("unknown").astype(str)
        for competition, group in frame.groupby(labels, sort=True):
            by_competition.append(
                {
                    "competition": str(competition),
                    "n": int(len(group)),
                    "clv_price": _mean_ci(group, "clv_price")["mean"],
                }
            )
    matched = int(len(frame))
    return {
        "n": matched,
        "eligible": eligible,
        "candidates": total,
        "coverage": (matched / eligible) if eligible else 0.0,
        "clv_price": interval("clv_price"),
        "clv_prob": interval("clv_prob"),
        "by_competition": by_competition,
    }


def _block(frame: pd.DataFrame) -> dict[str, Any]:
    return {
        "value": int(len(frame)),
        "mean_edge": float(frame["edge"].mean()) if len(frame) else None,
        "clv_prob": _mean_ci(frame, "clv_prob"),
        "clv_price": _mean_ci(frame, "clv_price"),
        "edge_vs_sharp": _mean_ci(frame, "edge_vs_sharp"),
    }


def _split(frame: pd.DataFrame, column: str) -> dict[str, Any]:
    if frame.empty:
        return {}
    labels = frame[column].fillna("unknown").astype(str)
    return {
        str(label): _block(group)
        for label, group in frame.groupby(labels, sort=True)
    }


def _realised_block(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty or "profit" not in frame.columns:
        return {
            "n": 0,
            "won": 0,
            "lost": 0,
            "push": 0,
            "profit": 0.0,
            "yield": None,
            "profit_ci": _mean_ci(pd.DataFrame(), "profit"),
        }
    profit = pd.to_numeric(frame["profit"], errors="coerce")
    usable = frame[profit.notna()].copy()
    usable["profit"] = profit[profit.notna()]
    if usable.empty:
        return _realised_block(pd.DataFrame())
    results = usable["result"].astype(str) if "result" in usable else pd.Series()
    return {
        "n": int(len(usable)),
        "won": int((results == "won").sum()) if len(results) else 0,
        "lost": int((results == "lost").sum()) if len(results) else 0,
        "push": int((results == "push").sum()) if len(results) else 0,
        "profit": float(usable["profit"].sum()),
        "yield": float(usable["profit"].mean()),
        "profit_ci": _mean_ci(usable, "profit"),
    }


def _realised(frame: pd.DataFrame) -> dict[str, Any]:
    if frame is None or frame.empty or "result" not in frame.columns:
        return {**_realised_block(pd.DataFrame()), "by_competition": {}}
    settled = frame[frame["result"].notna()].copy()
    if settled.empty:
        return {**_realised_block(pd.DataFrame()), "by_competition": {}}
    block = _realised_block(settled)
    labels = settled["competition"].fillna("unknown").astype(str)
    block["by_competition"] = {
        str(label): _realised_block(group)
        for label, group in settled.groupby(labels, sort=True)
    }
    return block


def _empty_report() -> dict[str, Any]:
    empty = _block(pd.DataFrame())
    return {
        "candidates": 0,
        "value": 0,
        "mean_edge_value": None,
        "clv_prob": empty["clv_prob"],
        "clv_price": empty["clv_price"],
        "edge_vs_sharp": empty["edge_vs_sharp"],
        "by_competition": {},
        "by_sport": {},
        "realised": _realised(pd.DataFrame()),
        "credits": None,
    }


def report(ctx: Any) -> dict[str, Any]:
    """Edge, closing-line value and realised yield on the stored value bets.

    CLV is measured on flagged value bets only, in two independent views. The
    fair-probability view is ``p_close - p_fair``, where ``p_close`` is
    Pinnacle's de-vigged closing probability. The price view is
    ``unibet_price / unibet_close_price - 1``: the book actually bet at, at the
    price paid, against that same book's closing price. A bet with no Unibet
    close has no price CLV and is reported as missing.

    ``edge_vs_sharp`` is ``unibet_price / close_price - 1`` against the Pinnacle
    close. It is a diagnostic of the entry price against the sharp line, not
    CLV, and it is reported separately so the two are never conflated.

    ``realised`` is the flat-stake settlement: profit is ``payout - 1``, a push
    pays the stake back, and the interval clusters on ``event_id`` so several
    bets on one match count once. ``credits`` is the metered capture spend.
    """
    candidates = _read_table(ctx, "value_candidates")
    if candidates.empty:
        result = _empty_report()
        result["credits"] = credit_summary(ctx)
        return result
    for column in ("unibet_price", "p_fair", "edge", "margin", "threshold"):
        candidates[column] = pd.to_numeric(candidates[column], errors="coerce")
    candidates["is_value"] = candidates["is_value"].astype(bool)
    value = unique_value_bets(candidates[candidates["is_value"]].copy())

    result = _empty_report()
    result["candidates"] = int(len(candidates))
    result["value"] = int(len(value))
    result["mean_edge_value"] = (
        float(value["edge"].mean()) if len(value) else None
    )
    result["realised"] = _realised(value)
    result["credits"] = credit_summary(ctx)
    if value.empty:
        return result

    cutoffs = (
        candidates.dropna(subset=["start_time"])
        .groupby("event_id")["start_time"]
        .first()
        .to_dict()
    )
    closes = closing_price(ctx, before=cutoffs)
    probabilities = _closing_probabilities(closes)
    book_closes = unibet_closing_price(ctx, before=cutoffs)

    values = value.merge(
        closes[["event_id", "market", "selection", "price"]].rename(
            columns={"price": "close_price"}
        ),
        on=["event_id", "market", "selection"],
        how="left",
    )
    values = values.merge(
        book_closes[["event_id", "market", "selection", "price"]].rename(
            columns={"price": "unibet_close_price"}
        ),
        on=["event_id", "market", "selection"],
        how="left",
    )
    values = values.merge(
        probabilities,
        on=["event_id", "market", "selection"],
        how="left",
    )
    values["clv_prob"] = values["p_close"] - values["p_fair"]
    values["edge_vs_sharp"] = values["unibet_price"] / values["close_price"] - 1.0
    values["clv_price"] = (
        values["unibet_price"] / values["unibet_close_price"] - 1.0
    )

    result["clv_prob"] = _mean_ci(values, "clv_prob")
    result["clv_price"] = _mean_ci(values, "clv_price")
    result["edge_vs_sharp"] = _mean_ci(values, "edge_vs_sharp")
    result["by_competition"] = _split(values, "competition")
    result["by_sport"] = _split(values, "sport")
    return result
