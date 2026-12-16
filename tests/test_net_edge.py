from __future__ import annotations

import pandas as pd
import pytest

from paperlab.report import _net_edge_series, _valid_clv_frame


def test_net_edge_levers_cheap_contracts() -> None:
    frame = pd.DataFrame(
        [
            {
                "clv": 0.03,
                "entry_price": 0.30,
                "entry_fee": 0.049,
                "stake": 1.0,
            },
            {
                "clv": 0.03,
                "entry_price": 0.60,
                "entry_fee": 0.028,
                "stake": 1.0,
            },
        ]
    )
    edges = _net_edge_series(frame)
    assert len(edges) == 2
    # 0.03 / 0.30 - 0.049 = +0.051 ; 0.03 / 0.60 - 0.028 = +0.022
    assert edges.iloc[0] == pytest.approx(0.051)
    assert edges.iloc[1] == pytest.approx(0.022)
    # the cheap contract carries more edge for the same price-point CLV
    assert edges.iloc[0] > edges.iloc[1]


def test_net_edge_skips_invalid_rows() -> None:
    frame = pd.DataFrame(
        [
            {"clv": None, "entry_price": 0.50, "entry_fee": 0.035, "stake": 1.0},
            {"clv": 0.05, "entry_price": 0.0, "entry_fee": 0.035, "stake": 1.0},
            {"clv": 0.02, "entry_price": 0.50, "entry_fee": 0.035, "stake": 1.0},
        ]
    )
    edges = _net_edge_series(frame)
    assert len(edges) == 1
    assert edges.iloc[0] == pytest.approx(0.02 / 0.50 - 0.035)


def test_net_edge_handles_missing_columns() -> None:
    assert len(_net_edge_series(pd.DataFrame({"clv": [0.01]}))) == 0


def test_valid_clv_frame_drops_null_and_in_play_rows() -> None:
    frame = pd.DataFrame(
        {"clv_valid": [1, 0, None], "clv": [0.03, 0.40, 0.40]}
    )
    kept = _valid_clv_frame(frame)
    assert list(kept["clv"]) == [0.03]
    # an unknown capture time is not evidence of a pre-event close
    assert _valid_clv_frame(pd.DataFrame({"clv": [0.03]})).empty


def test_mean_of_ratios_outweighs_ratio_of_means() -> None:
    frame = pd.DataFrame(
        [
            {"clv": 0.02, "entry_price": 0.10, "entry_fee": 0.0, "stake": 1.0},
            {"clv": 0.02, "entry_price": 0.10, "entry_fee": 0.0, "stake": 1.0},
            {"clv": 0.02, "entry_price": 0.10, "entry_fee": 0.0, "stake": 1.0},
            {"clv": 0.02, "entry_price": 0.60, "entry_fee": 0.0, "stake": 1.0},
        ]
    )
    edges = _net_edge_series(frame)
    mean_of_ratios = float(edges.mean())
    ratio_of_means = float(frame["clv"].mean() / frame["entry_price"].mean())
    assert mean_of_ratios > ratio_of_means
    assert mean_of_ratios == pytest.approx((0.2 * 3 + 0.02 / 0.6) / 4)
    assert ratio_of_means == pytest.approx(0.02 / 0.225)
