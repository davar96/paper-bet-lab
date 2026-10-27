from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.cli import closing_target


def test_closing_target_uses_earlier_market_close() -> None:
    start = datetime(2026, 10, 24, 19, 30, tzinfo=timezone.utc)
    close = start - timedelta(minutes=67)
    assert closing_target(start, close) == close - timedelta(minutes=60)


def test_closing_target_defaults_to_start_window() -> None:
    start = datetime(2026, 10, 24, 19, 30, tzinfo=timezone.utc)
    close = start + timedelta(minutes=30)
    assert closing_target(start, close) == start - timedelta(minutes=45)
