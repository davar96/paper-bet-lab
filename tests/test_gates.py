from __future__ import annotations

import pandas as pd

from paperlab.report import _cluster_net_edge, _gate_rows


def row(event: str, clv: float, price: float, fee: float = 0.0) -> dict:
    return {
        "event_ticker": event,
        "clv": clv,
        "entry_price": price,
        "entry_fee": fee,
        "stake": 1.0,
    }


def test_cluster_collapses_repeated_events() -> None:
    # two bets on the same event must count once
    frame = pd.DataFrame(
        [
            row("A", 0.03, 0.30),
            row("A", 0.03, 0.30),
            row("B", 0.03, 0.30),
        ]
    )
    result = _cluster_net_edge(frame)
    assert result is not None
    assert result["n_events"] == 2
    assert result["mean"] == 0.10  # 0.03 / 0.30


def test_cluster_reports_interval_when_enough_events() -> None:
    frame = pd.DataFrame(
        [row(f"E{i}", 0.01 + 0.01 * i, 0.30) for i in range(5)]
    )
    result = _cluster_net_edge(frame)
    assert result is not None
    assert result["n_events"] == 5
    assert result["ci_low"] is not None and result["ci_high"] is not None
    assert result["ci_low"] < result["mean"] < result["ci_high"]


def test_cluster_zero_variance_collapses_interval() -> None:
    frame = pd.DataFrame([row(f"E{i}", 0.03, 0.30) for i in range(5)])
    result = _cluster_net_edge(frame)
    assert result is not None
    assert result["ci_low"] == result["mean"] == result["ci_high"]


def test_cluster_needs_event_ticker() -> None:
    frame = pd.DataFrame([{"clv": 0.01, "entry_price": 0.5, "entry_fee": 0.0, "stake": 1.0}])
    assert _cluster_net_edge(frame) is None


def test_gate_rows_fire_direction() -> None:
    rows = _gate_rows(
        {
            "primary": {"n_events": 100, "mean": 0.05, "ci_low": 0.01, "ci_high": 0.09},
            "control": {"n_events": 40, "mean": -0.10, "ci_low": -0.20, "ci_high": 0.02},
        }
    )
    primary, control = rows
    assert primary["fired"] is True  # lower bound > 0
    assert control["fired"] is False  # upper bound not < 0


def test_gate_rows_control_fires_when_negative() -> None:
    rows = _gate_rows(
        {
            "control": {"n_events": 40, "mean": -0.10, "ci_low": -0.20, "ci_high": -0.01}
        }
    )
    assert rows[0]["fired"] is True
