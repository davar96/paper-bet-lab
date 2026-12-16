from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from paperlab.lineup_model import (
    PlayerState,
    align_to_market,
    fit_player_state,
    one_x_two,
    predict_match,
    walk_forward_player,
)


def _matches() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "match_id": 1,
                "season": "2015/16",
                "date": pd.Timestamp("2015-08-22"),
                "home_team": "Strong",
                "away_team": "Weak",
                "home_goals": 3,
                "away_goals": 0,
            },
            {
                "match_id": 2,
                "season": "2015/16",
                "date": pd.Timestamp("2015-08-29"),
                "home_team": "Weak",
                "away_team": "Strong",
                "home_goals": 0,
                "away_goals": 2,
            },
            {
                "match_id": 3,
                "season": "2015/16",
                "date": pd.Timestamp("2015-09-12"),
                "home_team": "Strong",
                "away_team": "Weak",
                "home_goals": 2,
                "away_goals": 1,
            },
            {
                "match_id": 4,
                "season": "2015/16",
                "date": pd.Timestamp("2015-09-19"),
                "home_team": "Weak",
                "away_team": "Strong",
                "home_goals": 1,
                "away_goals": 3,
            },
        ]
    )


def _lineups() -> pd.DataFrame:
    rows = []
    for match in _matches().itertuples(index=False):
        for team, start in (("Strong", 100), ("Weak", 200)):
            for offset in range(11):
                rows.append(
                    {
                        "match_id": match.match_id,
                        "season": match.season,
                        "team": team,
                        "player_id": start + offset,
                        "player_name": f"{team}-{offset}",
                        "minutes": 90.0,
                        "started": True,
                    }
                )
    return pd.DataFrame(rows)


def test_one_x_two_sums_to_one_and_responds_to_goals() -> None:
    probs = one_x_two(1.8, 0.8)
    assert sum(probs) == pytest.approx(1.0)
    assert probs[0] > probs[2]
    even = one_x_two(1.2, 1.2)
    assert even[0] == pytest.approx(even[2])


def test_predict_match_prefers_the_stronger_lineup() -> None:
    state = PlayerState(
        version="t",
        index={1: 0, 2: 1},
        attack=np.array([0.6, 0.0]),
        defence=np.array([0.0, 0.0]),
        intercept=0.2,
        home=0.1,
        alpha=1.0,
        train_matches=1,
        train_rows=2,
    )
    lam_strong, _ = predict_match(state, {1: 90.0}, {2: 90.0})
    lam_weak, _ = predict_match(state, {2: 90.0}, {1: 90.0})
    assert lam_strong > lam_weak


def test_fit_player_state_produces_a_usable_state() -> None:
    state = fit_player_state(_matches(), _lineups(), alpha=1.0)
    assert state.train_matches == 4
    assert len(state.attack) == len(state.index)
    lam_home, lam_away = predict_match(
        state,
        {100 + offset: 90.0 for offset in range(11)},
        {200 + offset: 90.0 for offset in range(11)},
    )
    assert 0.05 <= lam_home <= 8.0
    assert 0.05 <= lam_away <= 8.0


def test_walk_forward_respects_the_date_split() -> None:
    probs = walk_forward_player(
        _matches(), _lineups(), test_from="2015-09-01", alpha=1.0
    )
    assert set(probs["match_id"]) == {"3", "4"}
    assert {"p_home", "p_draw", "p_away"}.issubset(probs.columns)
    assert np.allclose(probs[["p_home", "p_draw", "p_away"]].sum(axis=1), 1.0)


def test_align_to_market_matches_on_date_and_names() -> None:
    sb = _matches()[["match_id", "date", "home_team", "away_team"]].copy()
    market = pd.DataFrame(
        {
            "match_id": ["m1", "m2"],
            "date": [pd.Timestamp("2015-08-22"), pd.Timestamp("2015-08-29")],
            "home_team": ["Strong FC", "Weak FC"],
            "away_team": ["Weak FC", "Strong FC"],
            "home_goals": [3, 0],
            "away_goals": [0, 2],
        }
    )
    aligned = align_to_market(sb, market)
    assert len(aligned) == 2
    assert aligned["alignment_score"].min() >= 85.0
    assert set(aligned["market_index"]) == {0, 1}
