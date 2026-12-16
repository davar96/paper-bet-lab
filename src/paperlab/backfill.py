from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .config import AppContext
from .eventtime import resolve_event_start
from .kalshi import KalshiClient
from .kalshi_history import market_candlesticks
from .ledger import Ledger


def _start_time(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def closing_target(
    start: datetime | None,
    close_time: datetime | None,
    minutes: int,
) -> datetime | None:
    """Target timestamp for a horizon measured back from the real start."""
    if start is None:
        return None
    target = start - timedelta(minutes=minutes)
    if close_time is not None and close_time < start:
        target = min(target, close_time - timedelta(minutes=60))
    return target


def candle_price(candle: dict[str, Any]) -> float | None:
    """Two-sided mid from a candle, or None.

    The last-trade fallback is deliberately gone: a single print is not a
    closing line and, near settlement, encodes the outcome.
    """
    bid = candle.get("yes_bid") or {}
    ask = candle.get("yes_ask") or {}
    bid_value = float(bid.get("close_dollars") or 0.0)
    ask_value = float(ask.get("close_dollars") or 0.0)
    if 0.0 < bid_value < 1.0 and 0.0 < ask_value < 1.0:
        value = (bid_value + ask_value) / 2.0
        if 0.0 < value < 1.0:
            return value
    return None


def choose_candle(candles: list[dict[str, Any]], target_ts: int) -> dict[str, Any] | None:
    before = [
        candle
        for candle in candles
        if float(candle.get("end_period_ts") or 0) <= target_ts
        and candle_price(candle) is not None
    ]
    if before:
        return max(before, key=lambda candle: float(candle.get("end_period_ts") or 0))
    after = [
        candle
        for candle in candles
        if 0 <= float(candle.get("end_period_ts") or 0) - target_ts <= 900
        and candle_price(candle) is not None
    ]
    if after:
        return min(after, key=lambda candle: float(candle.get("end_period_ts") or 0))
    return None


def backfill_missing_closing(
    ctx: AppContext,
    days: int = 14,
    tickers: list[str] | None = None,
) -> dict[str, int]:
    filled = 0
    skipped = 0
    horizons = list(ctx.config.event_time.closing_horizons_minutes)
    primary = ctx.config.event_time.primary_horizon_minutes
    margin = ctx.config.event_time.validity_margin_minutes
    durations = ctx.config.event_time.durations_hours
    with Ledger(ctx) as ledger, KalshiClient(ctx) as client:
        candidates: dict[str, dict[str, Any]] = {}
        for row in ledger.predictions_needing_close(days=days):
            candidates.setdefault(str(row["market_ticker"]), row)
        for row in ledger.bets_needing_close(days=days):
            candidates.setdefault(str(row["market_ticker"]), row)
        if tickers is not None:
            wanted = {str(ticker) for ticker in tickers}
            candidates = {
                ticker: row
                for ticker, row in candidates.items()
                if ticker in wanted
            }
        for row in candidates.values():
            ticker = str(row["market_ticker"])
            sport = str(row.get("sport") or "tennis")
            try:
                market = client.get_market(ticker)
            except Exception as error:  # noqa: BLE001
                print(f"backfill skip {ticker}: {error}")
                skipped += 1
                continue
            start, _source = resolve_event_start(
                market.occurrence_time or market.start_time,
                market.close_time,
                sport,
                durations,
            )
            if start is None:
                skipped += 1
                continue
            targets = {
                horizon: closing_target(start, market.close_time, horizon)
                for horizon in horizons
            }
            targets = {h: t for h, t in targets.items() if t is not None}
            if not targets:
                skipped += 1
                continue
            window_start = min(targets.values()) - timedelta(hours=1)
            window_end = max(targets.values()) + timedelta(minutes=15)
            series = ticker.split("-", 1)[0]
            try:
                candles = market_candlesticks(
                    ctx,
                    series,
                    ticker,
                    int(window_start.timestamp()),
                    int(window_end.timestamp()),
                    interval=60,
                )
            except Exception as error:  # noqa: BLE001
                print(f"backfill candles {ticker}: {error}")
                skipped += 1
                continue
            closes: dict[int, tuple[float, str]] = {}
            for horizon, target in targets.items():
                candle = choose_candle(candles, int(target.timestamp()))
                if candle is None:
                    continue
                price = candle_price(candle)
                if price is None:
                    continue
                at = datetime.fromtimestamp(
                    float(candle.get("end_period_ts") or target.timestamp()),
                    tz=timezone.utc,
                )
                if at > start - timedelta(minutes=margin):
                    continue
                closes[horizon] = (price, at.isoformat())
            if not closes:
                skipped += 1
                continue
            count = ledger.apply_closes(
                ticker,
                closes,
                event_start=start.isoformat(),
                source="candles",
                primary_horizon=primary,
                margin_minutes=margin,
            )
            if count:
                filled += count
            else:
                skipped += 1
    return {"filled": filled, "skipped": skipped}
