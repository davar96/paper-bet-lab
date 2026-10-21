from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import AppContext
from .kalshi import Market
from .strategy import Pick


SCHEMA = """
CREATE TABLE IF NOT EXISTS bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy TEXT NOT NULL,
    event_ticker TEXT NOT NULL,
    series_ticker TEXT,
    tour TEXT,
    title TEXT,
    tournament TEXT,
    surface TEXT,
    start_time TEXT,
    market_ticker TEXT NOT NULL,
    player TEXT,
    side TEXT,
    entry_price REAL,
    entry_fee REAL,
    fair_prob REAL,
    model_prob REAL,
    edge REAL,
    ev REAL,
    stake REAL,
    status TEXT NOT NULL DEFAULT 'open',
    closing_price REAL,
    clv REAL,
    result TEXT,
    payout REAL,
    profit REAL,
    placed_at TEXT NOT NULL,
    closing_at TEXT,
    settled_at TEXT,
    model_version TEXT,
    raw_json TEXT,
    UNIQUE(strategy, event_ticker)
);
CREATE INDEX IF NOT EXISTS idx_bets_status ON bets(status);
CREATE INDEX IF NOT EXISTS idx_bets_start ON bets(start_time);
CREATE INDEX IF NOT EXISTS idx_bets_strategy ON bets(strategy);
CREATE TABLE IF NOT EXISTS cycle_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    message TEXT
);
"""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat() if value else None


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class Ledger:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.path: Path = ctx.db_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def current_bankroll(self) -> float:
        starting = self.ctx.config.bankroll.starting
        spent = self.conn.execute(
            "SELECT COALESCE(SUM(stake + entry_fee), 0) FROM bets"
        ).fetchone()[0]
        returned = self.conn.execute(
            "SELECT COALESCE(SUM(payout), 0) FROM bets WHERE status = 'settled'"
        ).fetchone()[0]
        return float(starting - spent + returned)

    def open_exposure(self) -> float:
        value = self.conn.execute(
            "SELECT COALESCE(SUM(stake), 0) FROM bets WHERE status = 'open'"
        ).fetchone()[0]
        return float(value)

    def realized_pnl(self) -> float:
        value = self.conn.execute(
            "SELECT COALESCE(SUM(profit), 0) FROM bets WHERE status = 'settled'"
        ).fetchone()[0]
        return float(value)

    def bets_today(self, strategy: str) -> int:
        today = utc_now().date().isoformat()
        value = self.conn.execute(
            "SELECT COUNT(*) FROM bets WHERE strategy = ? AND substr(placed_at, 1, 10) = ?",
            (strategy, today),
        ).fetchone()[0]
        return int(value)

    def has_event(self, strategy: str, event_ticker: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM bets WHERE strategy = ? AND event_ticker = ?",
            (strategy, event_ticker),
        ).fetchone()
        return row is not None

    def place_pick(self, pick: Pick) -> tuple[bool, str]:
        if self.has_event(pick.strategy, pick.event_ticker):
            return False, "duplicate"
        if self.bets_today(pick.strategy) >= self.ctx.config.strategy.max_bets_per_day:
            return False, "daily_limit"
        bankroll = self.current_bankroll()
        if bankroll <= self.ctx.config.bankroll.stop_below:
            return False, "stop_below"
        if bankroll < pick.stake + pick.entry_fee:
            return False, "insufficient_bankroll"
        max_exposure = (
            self.ctx.config.strategy.max_open_exposure_pct * bankroll
        )
        if self.open_exposure() + pick.stake > max_exposure:
            return False, "exposure_limit"
        now = utc_now().isoformat()
        self.conn.execute(
            """
            INSERT INTO bets (
                strategy, event_ticker, series_ticker, tour, title, tournament,
                surface, start_time, market_ticker, player, side, entry_price,
                entry_fee, fair_prob, model_prob, edge, ev, stake, status,
                placed_at, model_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                pick.strategy,
                pick.event_ticker,
                pick.series_ticker,
                pick.tour,
                pick.title,
                pick.tournament,
                pick.surface,
                pick.start_time,
                pick.market_ticker,
                pick.player,
                pick.side,
                pick.entry_price,
                pick.entry_fee,
                pick.fair_prob,
                pick.model_prob,
                pick.edge,
                pick.ev,
                pick.stake,
                now,
                pick.model_version,
            ),
        )
        self.conn.commit()
        return True, "placed"

    def place_picks(self, picks: Iterable[Pick]) -> list[tuple[Pick, bool, str]]:
        results: list[tuple[Pick, bool, str]] = []
        for pick in picks:
            results.append((pick, *self.place_pick(pick)))
        return results

    def open_bets(self) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM bets WHERE status = 'open' ORDER BY start_time ASC"
            )
        )

    def bets_starting_within(self, minutes: int) -> list[sqlite3.Row]:
        now = utc_now()
        cutoff = now + timedelta(minutes=minutes)
        rows = self.conn.execute(
            """
            SELECT * FROM bets
            WHERE status = 'open'
              AND start_time IS NOT NULL
              AND closing_price IS NULL
            ORDER BY start_time ASC
            """
        ).fetchall()
        result: list[sqlite3.Row] = []
        for row in rows:
            start = _parse_iso(row["start_time"])
            if start is None:
                continue
            if now - timedelta(minutes=15) <= start <= cutoff:
                result.append(row)
        return result

    def capture_closing(self, bet: sqlite3.Row, market: Market) -> bool:
        price = market.mid
        if price is None:
            price = market.last_price
        if price is None:
            return False
        clv = price - float(bet["entry_price"])
        self.conn.execute(
            """
            UPDATE bets
            SET closing_price = ?, clv = ?, closing_at = ?
            WHERE id = ?
            """,
            (price, clv, utc_now().isoformat(), bet["id"]),
        )
        self.conn.commit()
        return True

    def settle(self, bet: sqlite3.Row, market: Market) -> bool:
        result = (market.result or "").lower()
        if result not in {"yes", "no", "void"}:
            return False
        stake = float(bet["stake"])
        entry_price = float(bet["entry_price"])
        entry_fee = float(bet["entry_fee"])
        if result == "void":
            payout = stake
            profit = -entry_fee
        else:
            contracts = stake / entry_price
            payout = contracts if result == "yes" else 0.0
            profit = payout - stake - entry_fee
        self.conn.execute(
            """
            UPDATE bets
            SET status = 'settled', result = ?, payout = ?, profit = ?,
                settled_at = ?
            WHERE id = ?
            """,
            (result, payout, profit, utc_now().isoformat(), bet["id"]),
        )
        self.conn.commit()
        return True

    def void_stale(self, older_than_days: int = 10) -> int:
        cutoff = utc_now() - timedelta(days=older_than_days)
        rows = self.open_bets()
        count = 0
        for row in rows:
            start = _parse_iso(row["start_time"])
            if start is not None and start < cutoff:
                self.conn.execute(
                    """
                    UPDATE bets
                    SET status = 'settled', result = 'void', payout = stake,
                        profit = -entry_fee, settled_at = ?
                    WHERE id = ?
                    """,
                    (utc_now().isoformat(), row["id"]),
                )
                count += 1
        self.conn.commit()
        return count

    def begin_cycle(self) -> int:
        cursor = self.conn.execute(
            "INSERT INTO cycle_runs (started_at, status) VALUES (?, 'running')",
            (utc_now().isoformat(),),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def finish_cycle(self, run_id: int, status: str, message: str = "") -> None:
        self.conn.execute(
            """
            UPDATE cycle_runs
            SET finished_at = ?, status = ?, message = ?
            WHERE id = ?
            """,
            (utc_now().isoformat(), status, message, run_id),
        )
        self.conn.commit()

    def last_cycle(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM cycle_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def all_bets(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM bets ORDER BY placed_at ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    def status(self) -> dict[str, Any]:
        total = self.conn.execute("SELECT COUNT(*) FROM bets").fetchone()[0]
        open_count = self.conn.execute(
            "SELECT COUNT(*) FROM bets WHERE status = 'open'"
        ).fetchone()[0]
        settled = self.conn.execute(
            "SELECT COUNT(*) FROM bets WHERE status = 'settled'"
        ).fetchone()[0]
        return {
            "bankroll": round(self.current_bankroll(), 2),
            "realized_pnl": round(self.realized_pnl(), 2),
            "open_exposure": round(self.open_exposure(), 2),
            "total_bets": int(total),
            "open_bets": int(open_count),
            "settled_bets": int(settled),
        }
