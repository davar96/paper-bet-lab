from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paperlab.backfill import closing_target


def test_closing_target_is_measured_back_from_start() -> None:
    start = datetime(2026, 10, 24, 19, 30, tzinfo=timezone.utc)
    close = start + timedelta(minutes=150)
    assert closing_target(start, close, 360) == start - timedelta(minutes=360)


def test_closing_target_never_passes_market_close() -> None:
    start = datetime(2026, 10, 24, 19, 30, tzinfo=timezone.utc)
    close = start - timedelta(minutes=67)
    target = closing_target(start, close, 360)
    assert target is not None
    assert target <= close - timedelta(minutes=60)


def test_closing_target_returns_none_without_start() -> None:
    assert closing_target(None, None, 360) is None


def test_skill_report_clusters_duplicate_events() -> None:
    from paperlab.cli import _skill_report

    rows = [
        {"event_ticker": "E1", "model_prob": 0.9, "fair_prob": 0.5, "sport": "tennis"},
        {"event_ticker": "E1", "model_prob": 0.9, "fair_prob": 0.5, "sport": "tennis"},
        {"event_ticker": "E2", "model_prob": 0.2, "fair_prob": 0.5, "sport": "tennis"},
    ]
    block = _skill_report(rows, [0.0, 0.0, 0.0])["pooled"]
    assert block["n"] == 3
    assert block["n_events"] == 2
    # per-event diffs: 0.81 - 0.25 and 0.04 - 0.25
    assert block["mean"] == 0.175
