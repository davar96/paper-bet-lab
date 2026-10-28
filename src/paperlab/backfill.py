from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from datetime import timedelta
from .config import AppContext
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


def _closing_target(start: datetime | None, close_time: datetime | None) -> datetime | None:
    if start is None:
        return None
    target = start - timedelta(minutes=45)
    if close_time is not None and close_time < start:
        target = min(target, close_time - timedelta(minutes=60))
    return target


def candle_price(candle: dict[str, Any]) -> float | None:
    bid = candle.get("yes_bid") or {}
    ask = candle.get("yes_ask") or {}
    price = candle.get("price") or {}
    bid_value = float(bid.get("close_dollars") or 0.0)
    ask_value = float(ask.get("close_dollars") or 0.0)
    if 0.0 < bid_value < 1.0 and 0.0 < ask_value < 1.0:
        value = (bid_value + ask_value) / 2.0
        if 0.0 < value < 1.0:
            return value
    raw = float(price.get("close_dollars") or 0.0)
    if 0.0 < raw < 1.0:
        return raw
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
    fallback = [candle for candle in candles if candle_price(candle) is not None]
    if not fallback:
        return None
    return min(fallback, key=lambda candle: abs(float(candle.get("end_period_ts") or 0) - target_ts))


def backfill_missing_closing(
    ctx: AppContext,
    days: int = 14,
    tickers: list[str] | None = None,
) -> dict[str, int]:
    filled = 0
    skipped = 0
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
            start = _start_time(row.get("start_time"))
            if start is None:
                skipped += 1
                continue
            try:
                market = client.get_market(ticker)
            except Exception as error:  # noqa: BLE001
                print(f"backfill skip {ticker}: {error}")
                skipped += 1
                continue
            target = _closing_target(start, market.close_time)
            if target is None:
                skipped += 1
                continue
            series = ticker.split("-", 1)[0]
            start_ts = int(target.timestamp()) - 3600
            end_ts = int(target.timestamp()) + 900
            try:
                candles = market_candlesticks(
                    ctx, series, ticker, start_ts, end_ts, interval=60
                )
            except Exception as error:  # noqa: BLE001
                print(f"backfill candles {ticker}: {error}")
                skipped += 1
                continue
            candle = choose_candle(candles, int(target.timestamp()))
            if candle is None:
                skipped += 1
                continue
            price = candle_price(candle)
            if price is None:
                skipped += 1
                continue
            at = datetime.fromtimestamp(
                float(candle.get("end_period_ts") or target.timestamp()),
                tz=timezone.utc,
            ).isoformat()
            count = ledger.backfill_closing(ticker, price, at)
            if count:
                filled += count
            else:
                skipped += 1
    return {"filled": filled, "skipped": skipped}
