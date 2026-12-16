from __future__ import annotations

import pytest

from paperlab.backfill import candle_price, choose_candle


def candle(ts: int, bid: str, ask: str, price: str) -> dict:
    return {
        "end_period_ts": ts,
        "yes_bid": {"close_dollars": bid},
        "yes_ask": {"close_dollars": ask},
        "price": {"close_dollars": price},
    }


def test_candle_price_uses_two_sided_mid_only() -> None:
    assert candle_price(candle(1, "0.40", "0.44", "0.42")) == pytest.approx(0.42)
    # A 0/1 quote means the market has resolved; the last trade is not a close.
    assert candle_price(candle(1, "0.00", "1.00", "0.42")) is None
    assert candle_price(candle(1, "0.99", "1.00", "1.00")) is None


def test_choose_candle_prefers_candle_before_target() -> None:
    candles = [
        candle(100, "0.40", "0.42", "0.41"),
        candle(200, "0.50", "0.52", "0.51"),
        candle(400, "0.60", "0.62", "0.61"),
    ]
    selected = choose_candle(candles, 210)
    assert selected is not None
    assert selected["end_period_ts"] == 200
