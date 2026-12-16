from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from paperlab.football_markets import (
    MarketSpec,
    _aligned_lines,
    _settle,
    calibrated_strategy,
    handicap_probabilities,
    load_two_way_quotes,
    strategy_table,
    totals_probabilities,
)
from paperlab.football_model import score_matrix


def test_totals_probabilities_sum_to_one() -> None:
    matrix = score_matrix(1.6, 1.1, 0.0)
    probs = totals_probabilities(matrix, 2.5)
    assert probs["over"] + probs["under"] + probs["push"] == pytest.approx(1.0)
    assert probs["push"] == 0.0
    assert probs["over"] > probs["under"]


def test_low_scoring_model_prefers_under() -> None:
    probs = totals_probabilities(score_small(), 2.5)
    assert probs["under"] > probs["over"]


def score_small() -> np.ndarray:
    return score_matrix(0.7, 0.6, 0.0)


def test_handicap_push_only_on_whole_lines() -> None:
    matrix = score_matrix(1.5, 1.1, 0.0)
    half = handicap_probabilities(matrix, -0.5)
    whole = handicap_probabilities(matrix, -1.0)
    assert half["push"] == pytest.approx(0.0)
    assert whole["push"] > 0.0
    for probs in (half, whole):
        assert probs["home"] + probs["away"] + probs["push"] == pytest.approx(1.0)


def test_handicap_home_probability_falls_as_line_moves_against_home() -> None:
    matrix = score_matrix(1.8, 0.9, 0.0)
    easy = handicap_probabilities(matrix, 1.0)["home"]
    hard = handicap_probabilities(matrix, -1.5)["home"]
    assert easy > hard


def test_settlement_half_and_whole_lines() -> None:
    won, push = _settle("handicap", "home", -0.5, 2.0, 1.0)
    assert won and not push
    won, push = _settle("handicap", "home", -1.0, 2.0, 1.0)
    assert not won and push
    won, push = _settle("totals", "over", 2.5, 2.0, 1.0)
    assert won and not push
    won, push = _settle("totals", "under", 2.5, 2.0, 1.0)
    assert not won and not push


def _write_csv(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(
        [
            {
                "Date": "12/08/2023",
                "HomeTeam": "Arsenal",
                "AwayTeam": "Forest",
                "FTHG": 2,
                "FTAG": 1,
                "P>2.5": 1.42,
                "P<2.5": 2.93,
                "PC>2.5": 1.49,
                "PC<2.5": 2.65,
                "B365>2.5": 1.44,
                "B365<2.5": 2.75,
                "AHh": -1.5,
                "PAHH": 1.88,
                "PAHA": 2.01,
                "B365AHH": 1.90,
                "B365AHA": 2.00,
                "AHCh": -1.5,
                "PCAHH": 1.93,
                "PCAHA": 1.97,
            },
            {
                "Date": "13/08/2023",
                "HomeTeam": "Chelsea",
                "AwayTeam": "Liverpool",
                "FTHG": 1,
                "FTAG": 1,
                "P>2.5": 1.90,
                "P<2.5": 1.99,
                "PC>2.5": 1.85,
                "PC<2.5": 2.05,
                "B365>2.5": 1.90,
                "B365<2.5": 2.00,
                "AHh": -0.5,
                "PAHH": 1.95,
                "PAHA": 1.95,
                "B365AHH": 1.95,
                "B365AHA": 1.95,
                "AHCh": -0.25,
                "PCAHH": 2.00,
                "PCAHA": 1.91,
            },
        ]
    )
    frame.to_csv(path, index=False)


def test_load_two_way_quotes(ctx) -> None:
    _write_csv(ctx.raw_dir / "football" / "epl_2324.csv")
    quotes = load_two_way_quotes(ctx)
    assert not quotes.empty
    assert set(quotes["market"]) == {"totals", "handicap"}
    assert set(quotes["phase"]) == {"pre", "close"}
    totals = quotes[quotes["market"] == "totals"]
    assert set(totals["selection"]) == {"over", "under"}
    assert set(totals["line"]) == {2.5}
    handicap = quotes[quotes["market"] == "handicap"]
    assert set(handicap["selection"]) == {"home", "away"}
    # The second match moved its line, so its handicap quotes keep both lines.
    assert set(handicap["line"]) == {-1.5, -0.5, -0.25}


def test_aligned_lines_drops_moved_handicap(ctx) -> None:
    _write_csv(ctx.raw_dir / "football" / "epl_2324.csv")
    quotes = load_two_way_quotes(ctx)
    aligned = _aligned_lines(quotes)
    moved = quotes[quotes["match_id"].str.contains("Chelsea")]
    assert moved["match_id"].nunique() == 1
    assert set(aligned[aligned["market"] == "handicap"]["line"]) == {-1.5}


def _table(seasons: tuple[str, ...], n: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    for season in seasons:
        for i in range(n):
            market = rng.uniform(0.3, 0.7)
            model = float(np.clip(market + rng.normal(0, 0.05), 0.01, 0.99))
            won = int(rng.random() < model)
            rows.append(
                {
                    "match_id": f"{season}-{i}",
                    "season": season,
                    "league": "epl",
                    "date": pd.Timestamp("2023-08-11"),
                    "market": "handicap",
                    "line": -0.5,
                    "selection": "home",
                    "entry_odds": 1.0 / market + 0.02,
                    "entry_book": "ps",
                    "market_pre_prob": market,
                    "model_prob": model,
                    "won": won,
                    "push": 0,
                }
            )
    return pd.DataFrame(rows)


def test_calibrated_strategy_does_not_use_future_seasons() -> None:
    seasons = ("2021-22", "2022-23", "2023-24")
    table = _table(seasons)
    baseline = calibrated_strategy(table, threshold=-1.0, min_train=100)
    perturbed = table.copy()
    mask = perturbed["season"] == "2023-24"
    perturbed.loc[mask, "won"] = 1 - perturbed.loc[mask, "won"]
    after = calibrated_strategy(perturbed, threshold=-1.0, min_train=100)
    earlier = ("2021-22", "2022-23")
    left = baseline[baseline["season"].isin(earlier)].sort_values("match_id")
    right = after[after["season"].isin(earlier)].sort_values("match_id")
    assert len(left) > 0
    assert list(left["match_id"]) == list(right["match_id"])
    np.testing.assert_allclose(
        left["blend_prob"].astype(float).to_numpy(),
        right["blend_prob"].astype(float).to_numpy(),
    )


def test_calibrated_strategy_respects_threshold() -> None:
    table = _table(("2021-22", "2022-23"))
    loose = calibrated_strategy(table, threshold=-1.0, min_train=100)
    strict = calibrated_strategy(table, threshold=0.05, min_train=100)
    assert len(strict) <= len(loose)


def test_strategy_table_uses_previous_season_rates() -> None:
    # A missing rate row for a match must simply drop it, not invent a price.
    two_way = pd.DataFrame(
        {
            "match_id": ["m1", "m1", "m1", "m1"],
            "season": ["2023-24"] * 4,
            "division": ["E0"] * 4,
            "league": ["epl"] * 4,
            "date": [pd.Timestamp("2023-08-11")] * 4,
            "home_team": ["A"] * 4,
            "away_team": ["B"] * 4,
            "home_goals": [2.0] * 4,
            "away_goals": [1.0] * 4,
            "book": ["ps", "ps", "ps", "ps"],
            "phase": ["pre", "pre", "close", "close"],
            "market": ["handicap"] * 4,
            "line": [-0.5] * 4,
            "selection": ["home", "away", "home", "away"],
            "price": [1.9, 1.95, 1.88, 1.96],
        }
    )
    rates = pd.DataFrame(
        {
            "match_id": ["m1"],
            "season": ["2023-24"],
            "league": ["epl"],
            "lam_home": [1.6],
            "lam_away": [1.1],
            "rho": [0.0],
            "model_version": ["test"],
        }
    )
    table = strategy_table(two_way, rates, "handicap", "ps")
    assert len(table) == 2
    assert set(table["selection"]) == {"home", "away"}
    assert table["entry_odds"].tolist() == [1.9, 1.95]
    assert not strategy_table(two_way, rates.iloc[0:0], "handicap", "ps").shape[0]
