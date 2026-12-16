from __future__ import annotations

import numpy as np
import pandas as pd
from paperlab.tennis_v2 import _market_roi


def match_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"match_key": 1, "target": 1, "odds_w": 2.0, "odds_l": 2.0},
            {"match_key": 1, "target": 0, "odds_w": 2.0, "odds_l": 2.0},
        ]
    )


def test_market_roi_has_no_exchange_fee() -> None:
    probability = np.array([0.80, 0.20])
    result = _market_roi(match_frame(), probability)

    assert result is not None
    assert result["picks"] == 1
    assert result["wins"] == 1
    # A winning unit stake at decimal odds 2.0 returns exactly one unit.
    assert result["roi"] == 1.0


def test_market_roi_settles_loser_at_the_real_price() -> None:
    frame = pd.DataFrame(
        [
            {"match_key": 1, "target": 0, "odds_w": 1.50, "odds_l": 2.60},
            {"match_key": 1, "target": 1, "odds_w": 1.50, "odds_l": 2.60},
        ]
    )
    probability = np.array([0.70, 0.30])
    result = _market_roi(frame, probability)

    assert result is not None
    assert result["picks"] == 1
    assert result["roi"] == -1.0
