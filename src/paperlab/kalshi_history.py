from __future__ import annotations

import csv
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import httpx

from .config import AppContext


def _client(ctx: AppContext) -> httpx.Client:
    return httpx.Client(
        base_url=ctx.config.data.kalshi_base_url.rstrip("/"),
        timeout=30.0,
        headers={
            "User-Agent": "paper-bet-lab/0.1",
            "Accept": "application/json",
        },
    )


def _get(client: httpx.Client, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = client.get(path, params=params)
    response.raise_for_status()
    return response.json()


def iter_settled_events(
    ctx: AppContext,
    series_ticker: str,
    limit: int = 200,
    max_events: int | None = None,
) -> Iterable[dict[str, Any]]:
    count = 0
    cursor: str | None = None
    with _client(ctx) as client:
        while True:
            params: dict[str, Any] = {
                "series_ticker": series_ticker,
                "status": "settled",
                "limit": limit,
            }
            if cursor:
                params["cursor"] = cursor
            payload = _get(client, "/events", params=params)
            batch = payload.get("events") or []
            for event in batch:
                yield event
                count += 1
                if max_events is not None and count >= max_events:
                    return
            cursor = payload.get("cursor")
            if not cursor or not batch:
                return
            time.sleep(0.1)


def event_markets(ctx: AppContext, event_ticker: str) -> list[dict[str, Any]]:
    with _client(ctx) as client:
        payload = _get(
            client,
            "/markets",
            params={"event_ticker": event_ticker, "limit": 1000},
        )
    return list(payload.get("markets") or [])


def market_candlesticks(
    ctx: AppContext,
    series_ticker: str,
    market_ticker: str,
    start_ts: int,
    end_ts: int,
    interval: int = 60,
) -> list[dict[str, Any]]:
    with _client(ctx) as client:
        payload = _get(
            client,
            f"/series/{series_ticker}/markets/{market_ticker}/candlesticks",
            params={
                "start_ts": start_ts,
                "end_ts": end_ts,
                "period_interval": interval,
            },
        )
    return list(payload.get("candlesticks") or [])


def _timestamp(value: str | None) -> int | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def download_series_history(
    ctx: AppContext,
    series_ticker: str,
    max_events: int = 10,
    interval: int = 60,
) -> Path:
    target = ctx.raw_dir / "kalshi_history"
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{series_ticker}.csv"
    fieldnames = [
        "series_ticker",
        "event_ticker",
        "event_title",
        "market_ticker",
        "outcome",
        "result",
        "settlement_value",
        "start_time",
        "close_time",
        "candle_ts",
        "yes_bid",
        "yes_ask",
        "price",
        "volume",
        "open_interest",
    ]
    written = 0
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for event in iter_settled_events(
            ctx, series_ticker, max_events=max_events
        ):
            event_ticker = str(event.get("event_ticker") or "")
            if not event_ticker:
                continue
            for market in event_markets(ctx, event_ticker):
                market_ticker = str(market.get("ticker") or "")
                start = _timestamp(
                    market.get("occurrence_datetime")
                    or market.get("expected_expiration_time")
                )
                close = _timestamp(market.get("close_time"))
                if not market_ticker or start is None:
                    continue
                window_start = start - 3 * 86400
                window_end = (close or start) + 3600
                try:
                    candles = market_candlesticks(
                        ctx,
                        series_ticker,
                        market_ticker,
                        window_start,
                        window_end,
                        interval=interval,
                    )
                except Exception as error:  # noqa: BLE001 - keep other markets
                    print(f"skip candles {market_ticker}: {error}")
                    continue
                for candle in candles:
                    price = candle.get("price") or {}
                    bid = candle.get("yes_bid") or {}
                    ask = candle.get("yes_ask") or {}
                    writer.writerow(
                        {
                            "series_ticker": series_ticker,
                            "event_ticker": event_ticker,
                            "event_title": event.get("title", ""),
                            "market_ticker": market_ticker,
                            "outcome": market.get("yes_sub_title", ""),
                            "result": market.get("result", ""),
                            "settlement_value": market.get("settlement_value_dollars", ""),
                            "start_time": market.get("occurrence_datetime", ""),
                            "close_time": market.get("close_time", ""),
                            "candle_ts": candle.get("end_period_ts", ""),
                            "yes_bid": bid.get("close_dollars", ""),
                            "yes_ask": ask.get("close_dollars", ""),
                            "price": price.get("close_dollars", ""),
                            "volume": candle.get("volume_fp", ""),
                            "open_interest": candle.get("open_interest_fp", ""),
                        }
                    )
                    written += 1
    print(f"{series_ticker}: events={max_events} candles={written} -> {path}")
    return path
