from __future__ import annotations

from pathlib import Path

import pytest

from paperlab.config import (
    AppContext,
    BankrollConfig,
    Config,
    DataConfig,
    ModelConfig,
    StrategyConfig,
    TennisConfig,
)


@pytest.fixture()
def ctx(tmp_path: Path) -> AppContext:
    config = Config(
        bankroll=BankrollConfig(
            starting=100.0,
            currency="EUR",
            stake=1.0,
            stop_below=50.0,
        ),
        strategy=StrategyConfig(
            min_edge=0.05,
            min_ev=0.03,
            max_bets_per_day=5,
            max_open_exposure_pct=0.10,
            min_volume=500.0,
            min_open_interest=100.0,
            max_spread=0.05,
            min_price=0.10,
            max_price=0.90,
            lookahead_hours=48,
            closing_window_minutes=45,
            min_minutes_to_start=10,
        ),
        tennis=TennisConfig(),
        data=DataConfig(),
        model=ModelConfig(min_matches=0),
    )
    (tmp_path / "data" / "model").mkdir(parents=True)
    return AppContext(root=tmp_path, config=config)
