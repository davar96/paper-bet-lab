from __future__ import annotations

from paperlab.report import _metrics_for, build_report
import pandas as pd


def make_bets() -> list[dict]:
    return [
        {
            "strategy": "model",
            "status": "settled",
            "result": "yes",
            "stake": 1.0,
            "payout": 2.0,
            "profit": 0.965,
            "model_prob": 0.60,
            "fair_prob": 0.52,
            "clv": 0.03,
            "settled_at": "2026-01-02T00:00:00+00:00",
            "start_time": "2026-01-01T12:00:00+00:00",
            "tour": "atp",
            "title": "A vs B",
            "player": "A",
            "entry_price": 0.52,
            "closing_price": 0.55,
            "edge": 0.08,
        },
        {
            "strategy": "model",
            "status": "settled",
            "result": "no",
            "stake": 1.0,
            "payout": 0.0,
            "profit": -1.035,
            "model_prob": 0.58,
            "fair_prob": 0.50,
            "clv": -0.02,
            "settled_at": "2026-01-03T00:00:00+00:00",
            "start_time": "2026-01-02T12:00:00+00:00",
            "tour": "wta",
            "title": "C vs D",
            "player": "C",
            "entry_price": 0.50,
            "closing_price": 0.48,
            "edge": 0.08,
        },
    ]


def test_metrics(ctx) -> None:
    frame = pd.DataFrame(make_bets())
    metrics = _metrics_for(frame, ctx)
    assert metrics["settled"] == 2
    assert metrics["wins"] == 1
    assert metrics["losses"] == 1
    assert metrics["brier"] is not None
    assert metrics["avg_clv"] > 0


def test_build_report(ctx) -> None:
    metrics, html = build_report(make_bets(), ctx, "test", bankroll=99.93)
    assert metrics["settled"] == 2
    assert "Paper Bet Lab" in html
    assert "model" in html


def test_empty_chart_placeholder(ctx) -> None:
    metrics, html = build_report([], ctx, "test", bankroll=100.0)
    assert metrics["settled"] == 0
    assert "No settled bets yet — the chart appears after the first settlement." in html
    assert "<canvas id=\"bankroll\"" not in html
