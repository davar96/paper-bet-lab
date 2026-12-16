from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import AppContext
from .kalshi import Event, Market
from .strategy import Pick, fair_probabilities, sleeve_for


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
    sport TEXT,
    league TEXT,
    sleeve TEXT,
    rule TEXT,
    outcome TEXT,
    home_team TEXT,
    away_team TEXT,
    flags TEXT,
    settlement_value REAL,
    UNIQUE(sleeve, event_ticker)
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

MIGRATION_COLUMNS = {
    "sport": "TEXT",
    "league": "TEXT",
    "sleeve": "TEXT",
    "rule": "TEXT",
    "outcome": "TEXT",
    "home_team": "TEXT",
    "away_team": "TEXT",
    "flags": "TEXT",
    "settlement_value": "REAL",
    "event_start_time": "TEXT",
    "event_start_source": "TEXT",
    "occurrence_time": "TEXT",
    "closing_price_24h": "REAL",
    "closing_price_105m": "REAL",
    "clv_valid": "INTEGER",
    "clv_source": "TEXT",
    "entry_bid": "REAL",
    "entry_spread": "REAL",
    "execution": "TEXT",
}

PREDICTION_MIGRATION_COLUMNS = {
    "event_start_time": "TEXT",
    "event_start_source": "TEXT",
    "occurrence_time": "TEXT",
    "closing_price_24h": "REAL",
    "closing_price_105m": "REAL",
    "clv_valid": "INTEGER",
    "clv_source": "TEXT",
    "entry_bid": "REAL",
    "entry_spread": "REAL",
}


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


def _clv_valid_value(
    closing_at: str | None,
    event_start: str | None,
    margin_minutes: int = 30,
) -> int | None:
    at = _parse_iso(closing_at)
    start = _parse_iso(event_start)
    if at is None or start is None:
        return None
    return 1 if at <= start - timedelta(minutes=margin_minutes) else 0


def _legacy_sleeve(strategy: str | None, sport: str | None = None) -> str:
    sport = sport or "tennis"
    if strategy == "model":
        return "tennis_elo" if sport == "tennis" else f"{sport}_model"
    if strategy == "control":
        return f"{sport}_favorite"
    return strategy or "tennis_elo"


class Ledger:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.path: Path = ctx.db_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        columns = {
            str(row["name"])
            for row in self.conn.execute("PRAGMA table_info(bets)").fetchall()
        }
        for name, column_type in MIGRATION_COLUMNS.items():
            if name not in columns:
                self.conn.execute(f"ALTER TABLE bets ADD COLUMN {name} {column_type}")
        self.conn.execute(
            """
            UPDATE bets
            SET sport = COALESCE(sport, 'tennis'),
                league = COALESCE(league, tour),
                rule = COALESCE(
                    rule,
                    CASE strategy
                        WHEN 'model' THEN 'model'
                        WHEN 'control' THEN 'favorite'
                        ELSE strategy
                    END
                ),
                sleeve = COALESCE(
                    sleeve,
                    CASE strategy
                        WHEN 'model' THEN 'tennis_elo'
                        WHEN 'control' THEN 'tennis_favorite'
                        ELSE strategy
                    END
                ),
                outcome = COALESCE(outcome, player)
            WHERE sleeve IS NULL OR sport IS NULL
            """
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bets_sleeve ON bets(sleeve)"
        )
        self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_bets_sleeve_event "
            "ON bets(sleeve, event_ticker)"
        )
        # Tolerate databases created before the prediction table was introduced.
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sport TEXT,
                league TEXT,
                event_ticker TEXT NOT NULL,
                market_ticker TEXT NOT NULL,
                title TEXT,
                outcome TEXT,
                start_time TEXT,
                model_version TEXT NOT NULL,
                sleeve TEXT NOT NULL,
                model_prob REAL,
                fair_prob REAL,
                edge REAL,
                entry_price REAL,
                closing_price REAL,
                clv REAL,
                result TEXT,
                settlement_value REAL,
                status TEXT NOT NULL DEFAULT 'open',
                flags TEXT,
                created_at TEXT NOT NULL,
                closing_at TEXT,
                settled_at TEXT,
                UNIQUE(model_version, event_ticker, outcome)
            );
            CREATE INDEX IF NOT EXISTS idx_predictions_status ON predictions(status);
            CREATE INDEX IF NOT EXISTS idx_predictions_market ON predictions(market_ticker);
            """
        )
        prediction_columns = {
            str(row["name"])
            for row in self.conn.execute("PRAGMA table_info(predictions)").fetchall()
        }
        for name, column_type in PREDICTION_MIGRATION_COLUMNS.items():
            if name not in prediction_columns:
                self.conn.execute(
                    f"ALTER TABLE predictions ADD COLUMN {name} {column_type}"
                )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def configured_sleeves(self) -> list[str]:
        sleeves: list[str] = []
        sports = self.ctx.config.sports or {}
        for sport in sports:
            for rule in self.ctx.config.rules_for(sport):
                if sport == "tennis" and rule == "model":
                    sleeve = "tennis_elo"
                else:
                    sleeve = f"{sport}_{rule}"
                if sleeve not in sleeves:
                    sleeves.append(sleeve)
        if not sleeves:
            sleeves.append("tennis_elo")
        for sleeve in self.ctx.config.sleeves.extra_sleeves:
            if sleeve not in sleeves:
                sleeves.append(sleeve)
        for sleeve in self.ctx.config.sleeves.retired_sleeves:
            if sleeve not in sleeves:
                sleeves.append(sleeve)
        rows = self.conn.execute(
            "SELECT DISTINCT sleeve FROM bets WHERE sleeve IS NOT NULL"
        ).fetchall()
        for row in rows:
            sleeve = str(row["sleeve"])
            if sleeve not in sleeves:
                sleeves.append(sleeve)
        return sleeves

    def sleeve_starting(self, sleeve: str | None = None) -> float:
        return float(self.ctx.config.sleeves.starting)

    def current_bankroll(self, sleeve: str | None = None) -> float:
        if sleeve is not None:
            spent = self.conn.execute(
                "SELECT COALESCE(SUM(stake + entry_fee), 0) FROM bets "
                "WHERE sleeve = ?",
                (sleeve,),
            ).fetchone()[0]
            returned = self.conn.execute(
                "SELECT COALESCE(SUM(payout), 0) FROM bets "
                "WHERE status = 'settled' AND sleeve = ?",
                (sleeve,),
            ).fetchone()[0]
            return float(self.sleeve_starting(sleeve) - spent + returned)
        return sum(self.current_bankroll(item) for item in self.configured_sleeves())

    def open_exposure(self, sleeve: str | None = None) -> float:
        if sleeve is None:
            value = self.conn.execute(
                "SELECT COALESCE(SUM(stake), 0) FROM bets WHERE status = 'open'"
            ).fetchone()[0]
        else:
            value = self.conn.execute(
                "SELECT COALESCE(SUM(stake), 0) FROM bets "
                "WHERE status = 'open' AND sleeve = ?",
                (sleeve,),
            ).fetchone()[0]
        return float(value)

    def realized_pnl(self, sleeve: str | None = None) -> float:
        if sleeve is None:
            value = self.conn.execute(
                "SELECT COALESCE(SUM(profit), 0) FROM bets WHERE status = 'settled'"
            ).fetchone()[0]
        else:
            value = self.conn.execute(
                "SELECT COALESCE(SUM(profit), 0) FROM bets "
                "WHERE status = 'settled' AND sleeve = ?",
                (sleeve,),
            ).fetchone()[0]
        return float(value)

    def bets_today(self, sleeve: str) -> int:
        today = utc_now().date().isoformat()
        value = self.conn.execute(
            "SELECT COUNT(*) FROM bets WHERE sleeve = ? AND substr(placed_at, 1, 10) = ?",
            (sleeve, today),
        ).fetchone()[0]
        return int(value)

    def has_event(self, sleeve: str, event_ticker: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM bets WHERE sleeve = ? AND event_ticker = ?",
            (sleeve, event_ticker),
        ).fetchone()
        return row is not None

    def log_predictions(
        self,
        event: Event,
        probabilities: dict[str, float],
        model_version: str,
        sleeve: str | None = None,
    ) -> int:
        fair = fair_probabilities(event) or {}
        created = utc_now().isoformat()
        written = 0
        for market in event.markets:
            probability = probabilities.get(market.player)
            if probability is None:
                continue
            fair_prob = fair.get(market.player)
            entry_price = market.yes_ask
            if fair_prob is None or entry_price is None or entry_price <= 0:
                continue
            cursor = self.conn.execute(
                """
                INSERT OR IGNORE INTO predictions (
                    sport, league, event_ticker, market_ticker, title, outcome,
                    start_time, model_version, sleeve, model_prob, fair_prob,
                    edge, entry_price, status, flags, created_at,
                    event_start_time, event_start_source, occurrence_time,
                    entry_bid, entry_spread
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.sport,
                    event.league,
                    event.event_ticker,
                    market.ticker,
                    event.title,
                    market.player,
                    event.start_time.isoformat() if event.start_time else None,
                    model_version,
                    sleeve or sleeve_for(event.sport, "model"),
                    float(probability),
                    float(fair_prob),
                    float(probability - fair_prob),
                    float(entry_price),
                    "low_liquidity"
                    if market.volume < 500 or market.open_interest < 100
                    else "",
                    created,
                    event.start_time.isoformat() if event.start_time else None,
                    event.start_source,
                    event.occurrence_time.isoformat() if event.occurrence_time else None,
                    market.yes_bid,
                    market.spread,
                ),
            )
            written += int(cursor.rowcount > 0)
        self.conn.commit()
        return written

    def open_predictions(
        self,
        within_hours: int = 12,
        lookback_hours: int = 0,
    ) -> list[sqlite3.Row]:
        now = utc_now()
        cutoff = (now + timedelta(hours=within_hours)).isoformat()
        floor = (now - timedelta(hours=lookback_hours)).isoformat()
        return list(
            self.conn.execute(
                """
                SELECT * FROM predictions
                WHERE status = 'open'
                  AND (start_time IS NULL OR (start_time <= ? AND start_time >= ?))
                ORDER BY start_time ASC
                """,
                (cutoff, floor),
            )
        )

    def capture_prediction_closing(
        self,
        market_ticker: str,
        market: Market,
    ) -> int:
        if market.status.lower() not in {"active", "open"} or market.result:
            return 0
        price = self._quote_price(market)
        if price is None:
            return 0
        now = utc_now()
        rows = self.conn.execute(
            "SELECT id, entry_price, event_start_time, start_time FROM predictions "
            "WHERE market_ticker = ? AND status = 'open' AND closing_price IS NULL",
            (market_ticker,),
        ).fetchall()
        captured = 0
        for row in rows:
            start = _parse_iso(row["event_start_time"] or row["start_time"])
            if start is not None and now > start - timedelta(
                minutes=self.ctx.config.event_time.validity_margin_minutes
            ):
                continue
            self.conn.execute(
                "UPDATE predictions SET closing_price = ?, clv = ?, closing_at = ?, "
                "clv_valid = 1, clv_source = 'live' WHERE id = ?",
                (price, price - float(row["entry_price"]), now.isoformat(), row["id"]),
            )
            captured += 1
        self.conn.commit()
        return captured

    def settle_predictions(self, market: Market) -> int:
        result = (market.result or "").lower()
        if result not in {"yes", "no", "void", "scalar"}:
            return 0
        settlement_value = market.settlement_value
        if result == "scalar" and settlement_value is None:
            return 0
        rows = self.conn.execute(
            "SELECT id FROM predictions WHERE market_ticker = ? AND status = 'open'",
            (market.ticker,),
        ).fetchall()
        now = utc_now().isoformat()
        for row in rows:
            self.conn.execute(
                "UPDATE predictions SET status = 'settled', result = ?, "
                "settlement_value = ?, settled_at = ? WHERE id = ?",
                (result, settlement_value, now, row["id"]),
            )
        self.conn.commit()
        return len(rows)

    def predictions_needing_close(self, days: int = 14) -> list[dict[str, Any]]:
        now = utc_now()
        floor = (now - timedelta(days=days)).isoformat()
        ceiling = (now - timedelta(minutes=5)).isoformat()
        rows = self.conn.execute(
            """
            SELECT market_ticker, MIN(start_time) AS start_time,
                   MIN(event_start_time) AS event_start_time,
                   MIN(sport) AS sport
            FROM predictions
            WHERE closing_price IS NULL
              AND start_time IS NOT NULL
              AND start_time >= ?
              AND start_time <= ?
            GROUP BY market_ticker
            ORDER BY start_time ASC
            """,
            (floor, ceiling),
        ).fetchall()
        return [dict(row) for row in rows]

    def bets_needing_close(self, days: int = 14) -> list[dict[str, Any]]:
        now = utc_now()
        floor = (now - timedelta(days=days)).isoformat()
        ceiling = (now - timedelta(minutes=5)).isoformat()
        rows = self.conn.execute(
            """
            SELECT market_ticker, MIN(start_time) AS start_time,
                   MIN(event_start_time) AS event_start_time,
                   MIN(sport) AS sport
            FROM bets
            WHERE closing_price IS NULL
              AND start_time IS NOT NULL
              AND start_time >= ?
              AND start_time <= ?
            GROUP BY market_ticker
            ORDER BY start_time ASC
            """,
            (floor, ceiling),
        ).fetchall()
        return [dict(row) for row in rows]

    def apply_closes(
        self,
        market_ticker: str,
        closes: dict[int, tuple[float, str]],
        *,
        event_start: str | None,
        source: str,
        primary_horizon: int = 360,
        margin_minutes: int = 30,
    ) -> int:
        """Store closing prices captured at several pre-event horizons.

        ``closes`` maps horizon-minutes to ``(price, captured_at_iso)``. The
        primary horizon supplies ``closing_price``/``clv``; every stored point
        is checked against the resolved event start so an in-play capture can
        never pass as a closing line.
        """
        if not closes:
            return 0
        valid = {
            horizon: _clv_valid_value(at, event_start, margin_minutes)
            for horizon, (_, at) in closes.items()
        }
        primary = closes.get(primary_horizon)
        primary_valid = valid.get(primary_horizon)
        clause = " AND closing_price IS NULL" if primary is not None else ""

        updates: list[tuple[str, list[Any]]] = []
        for table in ("bets", "predictions"):
            assignments = ["clv_source = ?", "event_start_time = COALESCE(event_start_time, ?)"]
            params: list[Any] = [source, event_start]
            if primary is not None:
                price, at = primary
                assignments += [
                    "closing_price = ?",
                    "clv = ? - entry_price",
                    "closing_at = ?",
                    "clv_valid = ?",
                ]
                params += [price, price, at, primary_valid]
            for horizon, column in (
                (1440, "closing_price_24h"),
                (105, "closing_price_105m"),
            ):
                if horizon in closes:
                    assignments.append(f"{column} = ?")
                    params.append(closes[horizon][0])
            updates.append((f"UPDATE {table} SET {', '.join(assignments)} WHERE market_ticker = ?{clause}", params + [market_ticker]))

        total = 0
        for statement, params in updates:
            total += int(self.conn.execute(statement, params).rowcount)
        self.conn.commit()
        return total

    def backfill_closing(self, market_ticker: str, price: float, at: str | None) -> int:
        if not (0.0 < price < 1.0):
            return 0
        now = at or utc_now().isoformat()
        bets = self.conn.execute(
            "UPDATE bets SET closing_price = ?, clv = ? - entry_price, closing_at = ? "
            "WHERE market_ticker = ? AND closing_price IS NULL",
            (price, price, now, market_ticker),
        ).rowcount
        predictions = self.conn.execute(
            "UPDATE predictions SET closing_price = ?, clv = ? - entry_price, closing_at = ? "
            "WHERE market_ticker = ? AND closing_price IS NULL",
            (price, price, now, market_ticker),
        ).rowcount
        self.conn.commit()
        return int(bets + predictions)

    def clear_closing(self, market_ticker: str) -> int:
        bets = self.conn.execute(
            "UPDATE bets SET closing_price = NULL, clv = NULL, closing_at = NULL, "
            "clv_valid = NULL, closing_price_24h = NULL, closing_price_105m = NULL "
            "WHERE market_ticker = ?",
            (market_ticker,),
        ).rowcount
        predictions = self.conn.execute(
            "UPDATE predictions SET closing_price = NULL, clv = NULL, closing_at = NULL, "
            "clv_valid = NULL, closing_price_24h = NULL, closing_price_105m = NULL "
            "WHERE market_ticker = ?",
            (market_ticker,),
        ).rowcount
        self.conn.commit()
        return int(bets + predictions)

    def late_closes(self, grace_minutes: float = 30.0) -> list[dict[str, Any]]:
        """Closes captured too late to be a pre-event line.

        Uses ``event_start_time`` (the resolved kickoff), never the Kalshi
        occurrence timestamp, which is post-event.
        """
        rows = self.conn.execute(
            "SELECT id, market_ticker, sleeve, sport, event_start_time, start_time, "
            "closing_at, closing_price, clv, clv_valid FROM bets "
            "WHERE closing_at IS NOT NULL"
        ).fetchall()
        late: list[dict[str, Any]] = []
        for row in rows:
            start = _parse_iso(row["event_start_time"] or row["start_time"])
            at = _parse_iso(row["closing_at"])
            if start is None or at is None:
                continue
            limit = start - timedelta(minutes=grace_minutes)
            if at > limit:
                late.append(dict(row))
        return late

    def last_prediction_at(self) -> datetime | None:
        row = self.conn.execute(
            "SELECT MAX(created_at) FROM predictions"
        ).fetchone()
        return _parse_iso(row[0] if row else None)

    def all_predictions(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM predictions ORDER BY created_at ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    def prediction_coverage(self, days: int = 7) -> list[dict[str, Any]]:
        """Per-sport prediction counts and last-seen age, to expose silent gaps."""
        now = utc_now()
        floor = (now - timedelta(days=days)).isoformat()
        recent = {
            str(row["sport"]): int(row["n"])
            for row in self.conn.execute(
                "SELECT sport, COUNT(*) AS n FROM predictions "
                "WHERE created_at >= ? GROUP BY sport",
                (floor,),
            ).fetchall()
        }
        latest = {
            str(row["sport"]): row["last"]
            for row in self.conn.execute(
                "SELECT sport, MAX(created_at) AS last FROM predictions GROUP BY sport"
            ).fetchall()
        }
        coverage: list[dict[str, Any]] = []
        for sport in sorted(set(recent) | set(latest)):
            last_at = latest.get(sport)
            parsed = _parse_iso(last_at)
            coverage.append(
                {
                    "sport": sport,
                    "n_days": days,
                    "n_recent": recent.get(sport, 0),
                    "last_at": last_at,
                    "age_hours": (
                        round((now - parsed).total_seconds() / 3600.0, 1)
                        if parsed is not None
                        else None
                    ),
                }
            )
        return coverage

    def place_pick(self, pick: Pick) -> tuple[bool, str]:
        if self.has_event(pick.sleeve, pick.event_ticker):
            return False, "duplicate"
        if self.bets_today(pick.sleeve) >= self.ctx.config.strategy.max_bets_per_day:
            return False, "daily_limit"
        bankroll = self.current_bankroll(pick.sleeve)
        if bankroll <= self.ctx.config.sleeves.stop_below:
            return False, "stop_below"
        if bankroll < pick.stake + pick.entry_fee:
            return False, "insufficient_bankroll"
        max_exposure = (
            self.ctx.config.strategy.max_open_exposure_pct * bankroll
        )
        if self.open_exposure(pick.sleeve) + pick.stake > max_exposure:
            return False, "exposure_limit"
        now = utc_now().isoformat()
        self.conn.execute(
            """
            INSERT INTO bets (
                strategy, event_ticker, series_ticker, tour, title, tournament,
                surface, start_time, market_ticker, player, side, entry_price,
                entry_fee, fair_prob, model_prob, edge, ev, stake, status,
                placed_at, model_version, sport, league, sleeve, rule, outcome,
                home_team, away_team, flags, event_start_time,
                event_start_source, occurrence_time, entry_bid, entry_spread,
                execution
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pick.sleeve,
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
                pick.sport,
                pick.league,
                pick.sleeve,
                pick.rule,
                pick.outcome or pick.player,
                pick.home_team,
                pick.away_team,
                pick.flags,
                pick.event_start_time,
                pick.event_start_source,
                pick.occurrence_time,
                pick.entry_bid,
                pick.entry_spread,
                pick.execution,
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

    @staticmethod
    def _quote_price(market: Market) -> float | None:
        """A two-sided quote, or None.

        A 0/1 side means the market has resolved; falling back to
        `last_price` there would record a post-hoc price as a closing line.
        """
        bid, ask = market.yes_bid, market.yes_ask
        if bid is None or ask is None:
            return None
        if not (0.0 < bid < 1.0 and 0.0 < ask < 1.0):
            return None
        price = (bid + ask) / 2.0
        return price if 0.0 < price < 1.0 else None

    def capture_closing(self, bet: sqlite3.Row, market: Market) -> bool:
        if market.status.lower() not in {"active", "open"} or market.result:
            return False
        price = self._quote_price(market)
        if price is None:
            return False
        now = utc_now()
        start = _parse_iso(bet["event_start_time"] or bet["start_time"])
        if start is not None and now > start - timedelta(
            minutes=self.ctx.config.event_time.validity_margin_minutes
        ):
            return False
        clv = price - float(bet["entry_price"])
        self.conn.execute(
            """
            UPDATE bets
            SET closing_price = ?, clv = ?, closing_at = ?, clv_valid = 1,
                clv_source = 'live'
            WHERE id = ?
            """,
            (price, clv, now.isoformat(), bet["id"]),
        )
        self.conn.commit()
        return True

    def settle(self, bet: sqlite3.Row, market: Market) -> bool:
        result = (market.result or "").lower()
        if result not in {"yes", "no", "void", "scalar"}:
            return False
        stake = float(bet["stake"])
        entry_price = float(bet["entry_price"])
        entry_fee = float(bet["entry_fee"])
        settlement_value: float | None = None
        if result == "void":
            payout = stake
            profit = -entry_fee
        elif result == "scalar":
            if market.settlement_value is None:
                return False
            settlement_value = float(market.settlement_value)
            if not (0.0 <= settlement_value <= 1.0):
                return False
            contracts = stake / entry_price
            payout = contracts * settlement_value
            profit = payout - stake - entry_fee
        else:
            contracts = stake / entry_price
            payout = contracts if result == "yes" else 0.0
            profit = payout - stake - entry_fee
        self.conn.execute(
            """
            UPDATE bets
            SET status = 'settled', result = ?, payout = ?, profit = ?,
                settled_at = ?, settlement_value = ?
            WHERE id = ?
            """,
            (
                result,
                payout,
                profit,
                utc_now().isoformat(),
                settlement_value,
                bet["id"],
            ),
        )
        self.conn.commit()
        return True

    def void_sleeves(self, sleeves: Iterable[str]) -> list[int]:
        """Void every open bet on the named sleeves; returns the bet ids.

        A retired sleeve can never be settled through the normal cycle, so its
        open bets would otherwise sit in the open list forever. The stake comes
        back and only the entry fee is lost, the same accounting as
        :meth:`void_stale`.
        """
        names = sorted({str(sleeve) for sleeve in sleeves if sleeve})
        if not names:
            return []
        placeholders = ",".join("?" for _ in names)
        rows = self.conn.execute(
            f"SELECT id, stake, entry_fee FROM bets "
            f"WHERE status = 'open' AND sleeve IN ({placeholders})",
            names,
        ).fetchall()
        if not rows:
            return []
        stamp = utc_now().isoformat()
        self.conn.executemany(
            """
            UPDATE bets
            SET status = 'settled', result = 'void', payout = stake,
                profit = -coalesce(entry_fee, 0), settled_at = ?
            WHERE id = ?
            """,
            [(stamp, row["id"]) for row in rows],
        )
        self.conn.commit()
        return [int(row["id"]) for row in rows]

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

    def sleeve_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for sleeve in self.configured_sleeves():
            bets = self.conn.execute(
                "SELECT * FROM bets WHERE sleeve = ? ORDER BY placed_at",
                (sleeve,),
            ).fetchall()
            settled = [dict(row) for row in bets if row["status"] == "settled"]
            open_bets = [row for row in bets if row["status"] == "open"]
            realized = sum(float(row["profit"] or 0) for row in settled)
            staked = sum(float(row["stake"] or 0) for row in settled)
            leagues = sorted(
                {
                    str(row["league"])
                    for row in bets
                    if row["league"]
                }
            )
            rows.append(
                {
                    "sleeve": sleeve,
                    "sport": (dict(bets[0]).get("sport") if bets else sleeve.split("_", 1)[0]),
                    "league": (
                        leagues[0]
                        if len(leagues) == 1
                        else ("multiple" if leagues else "")
                    ),
                    "rule": (dict(bets[0]).get("rule") if bets else sleeve.rsplit("_", 1)[-1]),
                    "starting": round(self.sleeve_starting(sleeve), 2),
                    "bankroll": round(self.current_bankroll(sleeve), 2),
                    "realized_pnl": round(realized, 2),
                    "staked": round(staked, 2),
                    "roi": (realized / staked) if staked else 0.0,
                    "open_bets": len(open_bets),
                    "open_exposure": round(sum(float(row["stake"] or 0) for row in open_bets), 2),
                    "n": len(bets),
                    "settled": len(settled),
                    "retired": sleeve in self.ctx.config.sleeves.retired_sleeves,
                }
            )
        return rows

    def status(self) -> dict[str, Any]:
        total = self.conn.execute("SELECT COUNT(*) FROM bets").fetchone()[0]
        open_count = self.conn.execute(
            "SELECT COUNT(*) FROM bets WHERE status = 'open'"
        ).fetchone()[0]
        settled = self.conn.execute(
            "SELECT COUNT(*) FROM bets WHERE status = 'settled'"
        ).fetchone()[0]
        sleeves = self.sleeve_rows()
        return {
            "bankroll": round(self.current_bankroll(), 2),
            "realized_pnl": round(self.realized_pnl(), 2),
            "open_exposure": round(self.open_exposure(), 2),
            "total_bets": int(total),
            "open_bets": int(open_count),
            "settled_bets": int(settled),
            "sleeves": sleeves,
        }
