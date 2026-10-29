from __future__ import annotations

import pandas as pd

from paperlab.report import _cluster_net_edge, _gate_rows, _skill_gate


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


def test_gate_rows_status_direction() -> None:
    rows = _gate_rows(
        {
            "primary": {"n_events": 100, "mean": 0.05, "ci_low": 0.01, "ci_high": 0.09},
            "control": {"n_events": 40, "mean": -0.10, "ci_low": -0.20, "ci_high": 0.02},
        }
    )
    primary, control = rows
    assert primary["status"] == "FIRED"  # lower bound > 0
    assert control["status"] == "not fired"  # upper bound not < 0
    assert primary["n"] == 100
    assert primary["mean_display"] == "+5.0%"


def test_gate_rows_control_fires_when_negative() -> None:
    rows = _gate_rows(
        {
            "control": {"n_events": 40, "mean": -0.10, "ci_low": -0.20, "ci_high": -0.01}
        }
    )
    assert rows[0]["status"] == "FIRED"


def test_gate_rows_skill_gate_uses_brier_units() -> None:
    rows = _gate_rows(
        {
            "skill": {
                "n": 500,
                "mean": 0.0105,
                "ci_low": 0.0039,
                "ci_high": 0.0172,
            }
        }
    )
    skill = rows[0]
    assert skill["status"] == "NO SKILL"
    assert skill["mean_display"] == "+0.0105"
    assert skill["n"] == 500


def test_skill_gate_sign_and_threshold() -> None:
    def row(model: float, market: float, result: str) -> dict:
        return {
            "closing_price": 0.5,
            "result": result,
            "model_prob": model,
            "fair_prob": market,
        }

    # model is much worse than the market on every row -> positive diff
    rows = [row(0.9, 0.5, "no"), row(0.9, 0.5, "no"), row(0.9, 0.5, "no")]
    gate = _skill_gate(rows)
    assert gate is not None
    assert gate["mean"] > 0
    assert gate["ci_low"] is not None and gate["ci_low"] > 0  # NO SKILL

    # model matches the market -> diff exactly zero
    same = [row(0.5, 0.5, "no"), row(0.5, 0.5, "no")]
    gate_same = _skill_gate(same)
    assert gate_same is not None
    assert gate_same["mean"] == 0.0
    assert gate_same["ci_low"] == 0.0  # not > 0, so not NO SKILL


def test_skill_gate_skips_incomplete_rows() -> None:
    rows = [
        {"closing_price": None, "result": "yes", "model_prob": 0.5, "fair_prob": 0.5},
        {"closing_price": 0.5, "result": "void", "model_prob": 0.5, "fair_prob": 0.5},
    ]
    assert _skill_gate(rows)["n"] == 0
