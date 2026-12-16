"""Append-only SQLite store for live football 1X2 snapshots.

Every poll writes one row per book and selection, stamped with the capture time
and bucketed to the UTC hour. The bucket is part of the unique key, so a repeat
poll inside the same hour inserts nothing, while the next hour's poll lands as a
new snapshot. The first observation in a bucket wins and no bucket is ever
rewritten, which is what lets this store act as the point-in-time input of a
walk-forward: a decision taken at time ``T`` may only read quotes captured at or
before ``T``, and no later write can back-date a price.

The two write paths mirror the two sources: :func:`record_unibet` for the soft
price and :func:`record_sharp` for the Pinnacle benchmark. :func:`latest_snapshots`,
:func:`summarize_live` and :func:`closing_line` are the read paths; only
:func:`closing_line` consults ``start_time``, and it keeps quotes strictly
before kickoff so an in-play update can never become the closing line.

``selection`` uses the harness outcome names ``home``/``draw``/``away`` to
match :data:`paperlab.football_schema.OUTCOMES`.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

import numpy as np
import pandas as pd

from .config import AppContext
from .football_schema import OUTCOMES, overround
from .sharp import (
    BOOK as SHARP_BOOK,
    SOURCE as SHARP_SOURCE,
    SharpResult,
    fetch_pinnacle_h2h,
    sport_key_for,
)
from .unibet import (
    BOOK as UNIBET_BOOK,
    SOURCE as UNIBET_SOURCE,
    UnibetEvent,
    fetch_football_offers,
)

LIVE_DB_NAME = "football_live.db"

LIVE_COLUMNS = [
    "captured_at",
    "source",
    "book",
    "event_id",
    "league",
    "home_team",
    "away_team",
    "start_time",
    "selection",
    "price",
    "capture_bucket",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    source TEXT NOT NULL,
    book TEXT NOT NULL,
    event_id TEXT NOT NULL,
    league TEXT,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    start_time TEXT,
    selection TEXT NOT NULL,
    price REAL NOT NULL,
    raw TEXT,
    capture_bucket TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_quotes_bucket
    ON quotes(event_id, book, selection, capture_bucket);
CREATE INDEX IF NOT EXISTS idx_quotes_event ON quotes(event_id);
CREATE INDEX IF NOT EXISTS idx_quotes_captured ON quotes(captured_at);
"""

_INSERT = """
INSERT INTO quotes (
    captured_at, source, book, event_id, league, home_team, away_team,
    start_time, selection, price, raw, capture_bucket
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(event_id, book, selection, capture_bucket) DO NOTHING
"""

_SELECT_COLUMNS = """
    captured_at, source, book, event_id, league, home_team, away_team,
    start_time, selection, price, capture_bucket
"""


def live_db_path(ctx: AppContext) -> Path:
    return ctx.root / "data" / LIVE_DB_NAME


def _as_utc(value: datetime | str | None) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        parsed = datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def capture_bucket(at: datetime | str | None = None) -> str:
    """UTC date and hour, e.g. ``2026-10-29T14``; the idempotency window."""
    return _as_utc(at).strftime("%Y-%m-%dT%H")


def _stamp(at: datetime | str | None) -> str:
    """Fixed-width UTC timestamp; lexical order is chronological order."""
    return _as_utc(at).isoformat(timespec="seconds")


def _json(raw: Any) -> str | None:
    if raw is None:
        return None
    return json.dumps(raw, sort_keys=True, default=str)


@contextmanager
def _store(ctx: AppContext) -> Iterator[sqlite3.Connection]:
    path = live_db_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _write_rows(ctx: AppContext, rows: list[tuple[Any, ...]]) -> int:
    """Insert rows, ignoring buckets that already exist; return rows added."""
    if not rows:
        return 0
    with _store(ctx) as conn:
        before = conn.total_changes
        conn.executemany(_INSERT, rows)
        return int(conn.total_changes - before)


def _event_rows(
    event_id: str,
    league: str | None,
    home: str,
    away: str,
    start: datetime | None,
    captured_at: datetime,
    prices: dict[str, float],
    raw: dict[str, Any] | None,
    source: str,
    book: str,
) -> list[tuple[Any, ...]]:
    stamp = _stamp(captured_at)
    bucket = capture_bucket(captured_at)
    start_stamp = _stamp(start) if start is not None else None
    payload = _json(raw)
    return [
        (
            stamp,
            source,
            book,
            event_id,
            league,
            home,
            away,
            start_stamp,
            selection,
            float(price),
            payload,
            bucket,
        )
        for selection, price in prices.items()
    ]


def record_unibet(
    ctx: AppContext, events: Sequence[UnibetEvent] | None = None
) -> int:
    """Fetch (or accept) Unibet offers and insert the current hour bucket.

    Returns the number of rows inserted. Re-polling the same hour inserts
    nothing: the first capture in a bucket is kept so a later write cannot
    back-date a price.
    """
    offers = list(events) if events is not None else fetch_football_offers()
    rows: list[tuple[Any, ...]] = []
    for event in offers:
        rows.extend(
            _event_rows(
                event_id=event.event_id,
                league=event.league,
                home=event.home,
                away=event.away,
                start=event.start,
                captured_at=event.captured_at,
                prices=event.outcome_prices(),
                raw=event.raw,
                source=UNIBET_SOURCE,
                book=UNIBET_BOOK,
            )
        )
    return _write_rows(ctx, rows)


def record_sharp(
    ctx: AppContext,
    result: SharpResult | None = None,
    sport_keys: Sequence[str] | str | None = None,
) -> int:
    """Fetch (or accept) Pinnacle 1X2 and insert the current hour bucket.

    Without an explicit ``sport_keys`` the context's configured soccer leagues
    are mapped through :func:`paperlab.sharp.sport_key_for`; leagues without a
    mapping are dropped. A missing ``THE_ODDS_API_KEY`` writes nothing and
    returns 0.
    """
    if result is None:
        if sport_keys is None:
            leagues = list(ctx.config.data.soccer_leagues)
            sport_keys = [
                key for key in (sport_key_for(league) for league in leagues) if key
            ]
        result = fetch_pinnacle_h2h(sport_keys)
    rows: list[tuple[Any, ...]] = []
    for event in result.events:
        rows.extend(
            _event_rows(
                event_id=event.event_id,
                league=event.league,
                home=event.home,
                away=event.away,
                start=event.commence_time,
                captured_at=event.captured_at,
                prices=event.outcome_prices(),
                raw=event.raw,
                source=SHARP_SOURCE,
                book=SHARP_BOOK,
            )
        )
    return _write_rows(ctx, rows)


def _empty_live_frame() -> pd.DataFrame:
    frame = pd.DataFrame(columns=LIVE_COLUMNS)
    frame["captured_at"] = pd.to_datetime(frame["captured_at"], utc=True)
    frame["start_time"] = pd.to_datetime(frame["start_time"], utc=True)
    frame["price"] = pd.to_numeric(frame["price"])
    return frame


def latest_snapshots(
    ctx: AppContext,
    hours: float | None = 48,
    as_of: datetime | None = None,
) -> pd.DataFrame:
    """Latest quote per ``(event_id, book, selection)`` in the window.

    ``as_of`` is the reference instant (default: now). Quotes captured after it
    are invisible, so an evaluation date can be replayed without leaking later
    prices. ``hours=None`` means the whole store.
    """
    reference = _as_utc(as_of)
    sql = f"SELECT {_SELECT_COLUMNS} FROM quotes WHERE captured_at <= ?"
    params: list[Any] = [_stamp(reference)]
    if hours is not None:
        sql += " AND captured_at >= ?"
        params.append(_stamp(reference - timedelta(hours=float(hours))))
    with _store(ctx) as conn:
        rows = conn.execute(sql, params).fetchall()
    if not rows:
        return _empty_live_frame()
    frame = pd.DataFrame([dict(row) for row in rows], columns=LIVE_COLUMNS)
    frame["captured_at"] = pd.to_datetime(frame["captured_at"], utc=True)
    frame["start_time"] = pd.to_datetime(frame["start_time"], utc=True)
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    frame = frame.sort_values(
        ["event_id", "book", "selection", "captured_at"], kind="mergesort"
    )
    frame = frame.drop_duplicates(["event_id", "book", "selection"], keep="last")
    return (
        frame.sort_values(
            ["captured_at", "event_id", "book", "selection"], kind="mergesort"
        )
        .reset_index(drop=True)[LIVE_COLUMNS]
    )


def _overrounds(snapshots: pd.DataFrame) -> pd.DataFrame:
    """Per event and book, the de-vigged-needed margin of a complete 1X2 line."""
    rows: list[dict[str, Any]] = []
    if snapshots.empty:
        return pd.DataFrame(columns=["book", "event_id", "overround"])
    for (book, event_id), group in snapshots.groupby(["book", "event_id"], sort=True):
        prices = group.set_index("selection")["price"]
        if not set(OUTCOMES).issubset(prices.index):
            continue
        values = [float(prices[outcome]) for outcome in OUTCOMES]
        margin = overround(values)
        if margin is None:
            continue
        rows.append(
            {"book": str(book), "event_id": str(event_id), "overround": margin}
        )
    return pd.DataFrame(rows, columns=["book", "event_id", "overround"])


def _margin_stats(values: np.ndarray) -> dict[str, float | None]:
    if values.size == 0:
        return {"mean": None, "median": None, "min": None, "max": None}
    return {
        "mean": float(values.mean()),
        "median": float(np.median(values)),
        "min": float(values.min()),
        "max": float(values.max()),
    }


def summarize_live(
    ctx: AppContext,
    hours: float | None = None,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Per-book capture counts and overrounds.

    ``quotes`` is every row ever stored for that book; the other counts come
    from the latest snapshot view restricted to pre-match captures, so an
    in-play update cannot distort the pre-match margin. A market is counted
    only when all three prices are present.
    """
    with _store(ctx) as conn:
        rows = conn.execute(
            "SELECT book, source, COUNT(*) AS n FROM quotes GROUP BY book, source"
        ).fetchall()
        events_total = conn.execute(
            "SELECT COUNT(DISTINCT event_id) FROM quotes"
        ).fetchone()[0]
    stored: dict[str, dict[str, Any]] = {}
    for row in rows:
        book = str(row["book"])
        entry = stored.setdefault(book, {"source": str(row["source"]), "quotes": 0})
        entry["quotes"] += int(row["n"])

    snapshots = latest_snapshots(ctx, hours=hours, as_of=as_of)
    if not snapshots.empty:
        pre_match = snapshots["start_time"].isna() | (
            snapshots["captured_at"] < snapshots["start_time"]
        )
        snapshots = snapshots[pre_match]
    margins = _overrounds(snapshots)

    books: dict[str, dict[str, Any]] = {}
    for book in sorted(stored):
        group = (
            snapshots[snapshots["book"] == book]
            if not snapshots.empty
            else snapshots
        )
        book_margins = (
            margins.loc[margins["book"] == book, "overround"].to_numpy(dtype=float)
            if not margins.empty
            else np.empty(0)
        )
        stats = _margin_stats(book_margins)
        books[book] = {
            "source": stored[book]["source"],
            "quotes": int(stored[book]["quotes"]),
            "snapshots": int(len(group)),
            "events": int(group["event_id"].nunique()) if not group.empty else 0,
            "markets": int(book_margins.size),
            "overround_mean": stats["mean"],
            "overround_median": stats["median"],
            "overround_min": stats["min"],
            "overround_max": stats["max"],
        }
    return {
        "quotes": int(sum(entry["quotes"] for entry in stored.values())),
        "events": int(events_total or 0),
        "snapshots": int(len(snapshots)),
        "books": books,
    }


def closing_line(ctx: AppContext, event_id: str) -> dict[str, Any]:
    """Last pre-kickoff snapshot per book for one event.

    Returns ``{"event_id", "start_time", "books"}`` where every book maps to
    ``{"captured_at", "prices", "overround"}``. The cutoff is the earliest
    recorded kickoff, so two feeds that disagree on the start time err toward
    excluding a late price. Quotes captured at or after ``start_time`` are
    ignored, so the answer never includes an in-play price. With no
    ``start_time`` on record there is no closing line to report.
    """
    with _store(ctx) as conn:
        rows = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM quotes WHERE event_id = ? "
            "ORDER BY captured_at, book, selection",
            (str(event_id),),
        ).fetchall()
    if not rows:
        return {"event_id": str(event_id), "start_time": None, "books": {}}
    frame = pd.DataFrame([dict(row) for row in rows], columns=LIVE_COLUMNS)
    frame["captured_at"] = pd.to_datetime(frame["captured_at"], utc=True)
    frame["start_time"] = pd.to_datetime(frame["start_time"], utc=True)
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    start = frame["start_time"].min()
    if pd.isna(start):
        return {"event_id": str(event_id), "start_time": None, "books": {}}
    frame = frame[frame["captured_at"] < start]
    books: dict[str, dict[str, Any]] = {}
    for book, group in frame.groupby("book", sort=True):
        captured = group["captured_at"].max()
        snapshot = group[group["captured_at"] == captured]
        prices = {
            str(row.selection): float(row.price)
            for row in snapshot.itertuples(index=False)
            if np.isfinite(row.price)
        }
        margin = (
            overround([prices[outcome] for outcome in OUTCOMES])
            if set(OUTCOMES).issubset(prices)
            else None
        )
        books[str(book)] = {
            "captured_at": captured.to_pydatetime(),
            "prices": prices,
            "overround": margin,
        }
    return {
        "event_id": str(event_id),
        "start_time": start.to_pydatetime(),
        "books": books,
    }
