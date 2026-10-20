from __future__ import annotations

import pandas as pd
import pytest

from paperlab.model import (
    EloState,
    TennisModel,
    build_training_rows,
    expected_score,
    normalize_name,
    sigmoid,
)


def test_expected_score_symmetry() -> None:
    assert expected_score(1500, 1500) == 0.5
    assert expected_score(1600, 1500) > 0.5
    assert expected_score(1500, 1600) < 0.5
    assert expected_score(1600, 1500) + expected_score(1500, 1600) == pytest.approx(1.0)


def test_elo_update() -> None:
    state = EloState(k_factor=32)
    state.update("A", "B", "Hard")
    assert state.rating("A") > 1500
    assert state.rating("B") < 1500
    assert state.match_count("A") == 1
    assert state.surface_rating("A", "Hard") > 1500


def test_build_training_rows() -> None:
    frame = pd.DataFrame(
        [
            {
                "match_key": 0,
                "date": pd.Timestamp("2024-01-01"),
                "tour": "atp",
                "tourney_name": "Test",
                "surface": "Hard",
                "round": "F",
                "best_of": 3,
                "winner_name": "A",
                "loser_name": "B",
                "winner_rank": 1,
                "loser_rank": 2,
            }
        ]
    )
    training, state = build_training_rows(frame, 32)
    assert len(training) == 2
    assert set(training["target"]) == {0, 1}
    assert training.loc[0, "elo_diff"] == -training.loc[1, "elo_diff"]
    assert state.match_count("A") == 1


def test_name_normalization() -> None:
    assert normalize_name("Novak Đoković") == "novak dokovic"
    assert normalize_name("  Jannik   Sinner ") == "jannik sinner"


def test_model_predict() -> None:
    state = EloState()
    state.overall["A"] = 1600
    state.overall["B"] = 1500
    state.matches["A"] = 20
    state.matches["B"] = 20
    model = TennisModel(
        state=state,
        coefficient=0.003,
        intercept=0.0,
        min_matches=10,
        fuzzy_threshold=90,
        version="test",
    )
    prediction = model.predict("A", "B")
    assert prediction is not None
    assert prediction.probability_a > 0.5
    assert prediction.probability_a + prediction.probability_b == pytest.approx(1.0)
    assert sigmoid(0.0) == pytest.approx(0.5)
