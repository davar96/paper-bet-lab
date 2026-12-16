from __future__ import annotations

import pandas as pd
import pytest

from paperlab.report import _execution_counterfactual, _metrics_for, build_report


def make_bets() -> list[dict]:
    return [
        {
            "strategy": "model",
            "status": "settled",
            "result": "yes",
            "stake": 1.0,
            "entry_fee": 0.035,
            "entry_bid": 0.50,
            "payout": 2.0,
            "profit": 0.965,
            "model_prob": 0.60,
            "fair_prob": 0.52,
            "clv": 0.03,
            "clv_valid": 1,
            "settled_at": "2026-01-02T00:00:00+00:00",
            "start_time": "2026-01-01T12:00:00+00:00",
            "event_ticker": "EVENT-1",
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
            "entry_fee": 0.035,
            "entry_bid": 0.48,
            "payout": 0.0,
            "profit": -1.035,
            "model_prob": 0.58,
            "fair_prob": 0.50,
            "clv": -0.02,
            "clv_valid": 1,
            "settled_at": "2026-01-03T00:00:00+00:00",
            "start_time": "2026-01-02T12:00:00+00:00",
            "event_ticker": "EVENT-2",
            "tour": "wta",
            "title": "C vs D",
            "player": "C",
            "entry_price": 0.50,
            "closing_price": 0.48,
            "edge": 0.08,
        },
    ]


def bet(**overrides) -> dict:
    row = {
        "strategy": "model",
        "status": "settled",
        "result": "yes",
        "stake": 1.0,
        "entry_fee": 0.0,
        "payout": 1.0,
        "profit": 0.0,
        "model_prob": 0.60,
        "fair_prob": 0.60,
        "clv": 0.02,
        "clv_valid": 1,
        "settled_at": "2026-01-02T00:00:00+00:00",
        "event_ticker": "EVENT-1",
        "entry_price": 0.50,
        "closing_price": 0.52,
    }
    row.update(overrides)
    return row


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


def test_null_clv_valid_rows_are_excluded(ctx) -> None:
    frame = pd.DataFrame(
        [
            bet(clv=0.05, clv_valid=1),
            bet(clv=0.50, clv_valid=0, event_ticker="EVENT-2"),
            bet(clv=0.50, clv_valid=None, event_ticker="EVENT-3"),
        ]
    )
    metrics = _metrics_for(frame, ctx)
    assert metrics["clv_valid_n"] == 1
    assert metrics["clv_invalid_n"] == 2
    assert metrics["avg_clv"] == pytest.approx(0.05)
    assert metrics["net_edge_n"] == 1


def test_ratio_of_means_differs_from_mean_of_ratios(ctx) -> None:
    frame = pd.DataFrame(
        [bet(entry_price=0.10, clv=0.02, event_ticker=f"CHEAP-{i}") for i in range(3)]
        + [bet(entry_price=0.60, clv=0.02, event_ticker="PRICEY")]
    )
    metrics = _metrics_for(frame, ctx)
    mean_of_ratios = (0.02 / 0.10 * 3 + 0.02 / 0.60) / 4
    ratio_of_means = 0.02 / ((0.10 * 3 + 0.60) / 4)
    assert metrics["avg_net_edge"] == pytest.approx(mean_of_ratios)
    assert metrics["net_edge_ratio_of_means"] == pytest.approx(ratio_of_means)
    # the mean of ratios is levered by the cheap contracts; the ratio of
    # means is what an equally-weighted book actually earned
    assert metrics["avg_net_edge"] > metrics["net_edge_ratio_of_means"]
    assert metrics["net_edge_median"] == pytest.approx(0.02 / 0.10)
    assert metrics["clv_median"] == pytest.approx(0.02)


def test_void_stakes_excluded_from_roi_denominator(ctx) -> None:
    frame = pd.DataFrame(
        [
            bet(stake=1.0, profit=0.5, payout=1.5),
            bet(
                result="void",
                stake=5.0,
                profit=-0.1,
                payout=5.0,
                entry_fee=0.1,
                event_ticker="EVENT-2",
            ),
        ]
    )
    metrics = _metrics_for(frame, ctx)
    assert metrics["staked"] == pytest.approx(1.0)
    assert metrics["void_fees"] == pytest.approx(0.1)
    assert metrics["roi"] == pytest.approx(0.4)


def test_maker_counterfactual_improves_roi_when_bid_is_cheaper(ctx) -> None:
    frame = pd.DataFrame(
        [
            bet(entry_price=0.60, entry_bid=0.50, profit=0.60, payout=1.60),
            bet(entry_price=0.40, entry_bid=0.30, profit=-1.0, payout=0.0),
        ]
    )
    block = _execution_counterfactual(frame, ctx)
    assert block["n"] == 2
    assert block["skipped_n"] == 0
    assert block["maker_roi"] > block["taker_ask_roi"]
    assert block["taker_bid_roi"] > block["taker_ask_roi"]


def test_execution_skips_missing_entry_bid(ctx) -> None:
    frame = pd.DataFrame(
        [bet(entry_bid=0.45), bet(entry_bid=None, event_ticker="EVENT-2")]
    )
    block = _execution_counterfactual(frame, ctx)
    assert block["n"] == 1
    assert block["skipped_n"] == 1


def test_report_surfaces_honest_headline_and_execution(ctx) -> None:
    metrics, html = build_report(make_bets(), ctx, "test", bankroll=99.93)
    assert "mean of ratios (levered by cheap contracts)" in html
    assert "Execution counterfactual (hypothesis, not a result)" in html
    assert "Ratio of means" in html
    assert metrics["net_edge_ratio_of_means"] != metrics["avg_net_edge"]
    assert metrics["execution"]["n"] == 2


def test_retired_sleeve_bets_move_to_the_archive(ctx) -> None:
    bets = [
        bet(
            strategy="nba_model",
            sleeve="nba_model",
            status="open",
            result=None,
            title="OLD GAME",
            event_ticker="E-OLD",
            start_time="2026-01-05T00:00:00+00:00",
            edge=0.05,
        ),
        bet(
            strategy="nba_underdog",
            sleeve="nba_underdog",
            status="open",
            result=None,
            title="LIVE GAME",
            event_ticker="E-LIVE",
            start_time="2026-01-06T00:00:00+00:00",
            edge=0.05,
        ),
        bet(
            strategy="nba_model",
            sleeve="nba_model",
            title="OLD SETTLED",
            event_ticker="E-OLD-SETTLED",
            start_time="2026-01-04T00:00:00+00:00",
            edge=0.05,
        ),
    ]
    sleeve_rows = [
        {"sleeve": "nba_model", "retired": True, "starting": 100.0},
        {"sleeve": "nba_underdog", "retired": False, "starting": 100.0},
    ]
    metrics, html = build_report(
        bets, ctx, "test", bankroll=100.0, sleeve_rows=sleeve_rows
    )

    archive = html[html.index("<details>") : html.index("<h2>Open bets</h2>")]
    live = html[html.index("<h2>Open bets</h2>") :]

    assert metrics["open_bets"] == 1
    assert "LIVE GAME" in live
    assert "OLD GAME" not in live
    assert "OLD SETTLED" not in live
    assert "OLD GAME" in archive
    assert "OLD SETTLED" in archive
