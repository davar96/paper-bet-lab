from __future__ import annotations

import pandas as pd
import pytest

from paperlab.report import _net_edge_series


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
