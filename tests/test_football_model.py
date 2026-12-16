from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from paperlab.football_eval import BET_COLUMNS, StrategySpec, summarize
from paperlab.football_model import (
    PROB_COLUMNS,
    VERSION,
    expected_goals,
    fit_poisson_state,
    predict_state,
    run_model_strategy,
    walk_forward,
)
from paperlab.football_schema import QUOTE_COLUMNS

TEAMS = ("Alpha", "Beta", "Gamma")
STRENGTH = {"Alpha": 0.6, "Beta": 0.0, "Gamma": -0.6}


def league_frame(
    start_year: int = 2014, seasons: int = 4, seed: int = 1
) -> pd.DataFrame:
    """A deterministic three-team round robin, one home and away game per pair."""
    rng = np.random.default_rng(seed)
    rows: list[dict[str, object]] = []
    for year in range(start_year, start_year + seasons):
        first = pd.Timestamp(f"{year}-08-10")
        for home in TEAMS:
            for away in TEAMS:
                if home == away:
                    continue
                date = first + pd.Timedelta(days=int(rng.integers(0, 250)))
                home_rate = float(
                    np.exp(0.2 + STRENGTH[home] - STRENGTH[away] + 0.25)
                )
                away_rate = float(np.exp(0.2 + STRENGTH[away] - STRENGTH[home]))
                rows.append(
                    {
                        "date": date,
                        "home_team": home,
                        "away_team": away,
                        "home_goals": float(rng.poisson(home_rate)),
                        "away_goals": float(rng.poisson(away_rate)),
                    }
                )
    return pd.DataFrame(rows)


def season_of(dates: pd.Series) -> pd.Series:
    year = dates.dt.year.where(dates.dt.month >= 7, dates.dt.year - 1).astype(int)
    return pd.Series(
        [f"{value}-{str(value + 1)[-2:]}" for value in year], index=dates.index
    )


def results_frame(rich: pd.DataFrame, league: str = "epl") -> pd.DataFrame:
    matches = rich.copy()
    matches["season"] = season_of(matches["date"])
    matches["league"] = league
    matches["division"] = "E0"
    matches["match_id"] = [
        f"{season}:E0:{date:%Y-%m-%d}:{home}:{away}"
        for season, date, home, away in zip(
            matches["season"],
            matches["date"],
            matches["home_team"],
            matches["away_team"],
        )
    ]
    return matches[
        [
            "match_id",
            "season",
            "division",
            "league",
            "date",
            "home_team",
            "away_team",
            "home_goals",
            "away_goals",
        ]
    ]


def quote_frame(matches: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for row in matches.itertuples(index=False):
        for book, phase, prices in (
            ("ps", "pre", (2.6, 3.3, 3.2)),
            ("ps", "close", (2.5, 3.4, 3.3)),
            ("b365", "pre", (2.7, 3.4, 3.1)),
        ):
            rows.append(
                {
                    "match_id": row.match_id,
                    "season": row.season,
                    "division": row.division,
                    "league": row.league,
                    "date": row.date,
                    "home_team": row.home_team,
                    "away_team": row.away_team,
                    "home_goals": row.home_goals,
                    "away_goals": row.away_goals,
                    "book": book,
                    "phase": phase,
                    "odds_home": prices[0],
                    "odds_draw": prices[1],
                    "odds_away": prices[2],
                }
            )
    return pd.DataFrame(rows, columns=QUOTE_COLUMNS)


def test_dixon_coles_rho_raises_low_score_draw_probability() -> None:
    state = {
        "attack": {"Alpha": 0.2, "Beta": 0.0},
        "defense": {"Alpha": 0.0, "Beta": 0.1},
        "intercept": 0.2,
        "home_coefficient": 0.15,
        "rest_coefficient": 0.0,
        "last_dates": {},
        "rho": 0.0,
    }
    date = pd.Timestamp("2024-09-15")
    plain = predict_state(state, "Alpha", "Beta", date)
    corrected = predict_state({**state, "rho": -0.10}, "Alpha", "Beta", date)
    assert corrected[1] > plain[1]
    assert corrected[0] + corrected[1] + corrected[2] == pytest.approx(1.0)
    assert predict_state({**state, "rho": None}, "Alpha", "Beta", date) == (
        pytest.approx(plain)
    )


def test_fit_and_predict_are_sane_on_three_team_league() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=2)
    cutoff = pd.Timestamp("2018-08-01")
    state = fit_poisson_state(rich, cutoff)

    assert state["version"] == VERSION
    assert state["teams"] == sorted(TEAMS)
    assert state["train_rows"] == len(rich)
    assert -0.20 <= state["rho"] <= 0.10

    p_home, p_draw, p_away = predict_state(
        state, "Alpha", "Gamma", pd.Timestamp("2018-09-15")
    )
    assert p_home + p_draw + p_away == pytest.approx(1.0)
    assert 0.0 < p_home < 1.0
    assert 0.0 < p_draw < 1.0
    assert 0.0 < p_away < 1.0
    # Alpha is the strongest side and hosts the weakest one.
    assert p_home > p_away
    assert p_home > 0.5

    reversed_home = predict_state(state, "Gamma", "Alpha", pd.Timestamp("2018-09-15"))
    assert reversed_home[0] < p_home
    assert reversed_home[2] > p_away

    home_rate, away_rate = expected_goals(
        state, "Alpha", "Gamma", pd.Timestamp("2018-09-15")
    )
    assert home_rate > away_rate > 0.0


def test_predict_unknown_team_falls_back_to_league_average() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=3)
    state = fit_poisson_state(rich, pd.Timestamp("2018-08-01"))

    probs = predict_state(state, "Delta", "Gamma", pd.Timestamp("2018-09-15"))
    assert probs[0] + probs[1] + probs[2] == pytest.approx(1.0)
    assert all(0.0 < value < 1.0 for value in probs)

    unknown_home_rate, _ = expected_goals(
        state, "Delta", "Gamma", pd.Timestamp("2018-09-15")
    )
    neutral_home_rate, _ = expected_goals(
        state, "Unknown", "Gamma", pd.Timestamp("2018-09-15")
    )
    assert unknown_home_rate == pytest.approx(neutral_home_rate)


def test_fit_blends_xg_into_the_goal_target() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=4)
    rng = np.random.default_rng(5)
    with_xg = rich.copy()
    with_xg["home_xg"] = np.clip(
        with_xg["home_goals"] + rng.normal(0.0, 0.6, len(with_xg)), 0.0, None
    )
    with_xg["away_xg"] = np.clip(
        with_xg["away_goals"] + rng.normal(0.0, 0.6, len(with_xg)), 0.0, None
    )
    # Leave one xG value missing: that row must fall back to the raw goals.
    with_xg.loc[with_xg.index[0], "home_xg"] = np.nan

    blended = with_xg.copy()
    blended["home_goals"] = np.where(
        blended["home_xg"].notna(),
        0.7 * blended["home_xg"] + 0.3 * blended["home_goals"],
        blended["home_goals"],
    )
    blended["away_goals"] = 0.7 * blended["away_xg"] + 0.3 * blended["away_goals"]
    plain = blended.drop(columns=["home_xg", "away_xg"])

    cutoff = pd.Timestamp("2018-08-01")
    from_xg = fit_poisson_state(with_xg, cutoff)
    from_targets = fit_poisson_state(plain, cutoff)

    for team in TEAMS:
        assert from_xg["attack"][team] == pytest.approx(
            from_targets["attack"][team], rel=1e-9, abs=1e-9
        )
        assert from_xg["defense"][team] == pytest.approx(
            from_targets["defense"][team], rel=1e-9, abs=1e-9
        )
    # rho is fitted on the raw goals columns, so it may differ between the two
    # frames; the attack/defence rates are the part the xG blend must reproduce.
    assert expected_goals(
        from_xg, "Alpha", "Beta", pd.Timestamp("2018-09-15")
    ) == pytest.approx(
        expected_goals(from_targets, "Alpha", "Beta", pd.Timestamp("2018-09-15")),
        rel=1e-9,
    )


def test_state_is_unchanged_by_matches_after_the_cutoff() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=6)
    cutoff = pd.Timestamp("2017-08-01")
    before = fit_poisson_state(rich, cutoff)

    future = pd.DataFrame(
        [
            {
                "date": pd.Timestamp("2017-08-01"),  # exactly on the cutoff
                "home_team": "Alpha",
                "away_team": "Beta",
                "home_goals": 9.0,
                "away_goals": 0.0,
            },
            {
                "date": pd.Timestamp("2017-09-01"),
                "home_team": "Delta",  # a team that did not exist at the cutoff
                "away_team": "Gamma",
                "home_goals": 0.0,
                "away_goals": 7.0,
            },
            {
                "date": pd.Timestamp("2018-02-01"),
                "home_team": "Beta",
                "away_team": "Alpha",
                "home_goals": 5.0,
                "away_goals": 5.0,
            },
        ]
    )
    after = fit_poisson_state(
        pd.concat([rich, future], ignore_index=True), cutoff
    )

    assert before == after
    assert "Delta" not in after["teams"]
    assert after["train_rows"] == before["train_rows"] == len(rich)

    fixtures = [
        ("Alpha", "Beta", pd.Timestamp("2017-09-10")),
        ("Gamma", "Alpha", pd.Timestamp("2018-01-05")),
    ]
    for home, away, date in fixtures:
        assert predict_state(before, home, away, date) == pytest.approx(
            predict_state(after, home, away, date), rel=0, abs=0
        )


def test_walk_forward_season_output_does_not_depend_on_later_data() -> None:
    # Cutting the input at a season boundary must leave the earlier seasons'
    # probabilities bit-for-bit identical.
    rich = league_frame(start_year=2014, seasons=4, seed=7)
    matches = results_frame(rich)
    cutoff = matches.loc[matches["season"] == "2017-18", "date"].min()

    full = walk_forward({"epl": rich}, None, matches, min_train_matches=1, verbose=False)
    truncated = walk_forward(
        {"epl": rich[rich["date"] < cutoff]},
        None,
        matches[matches["date"] < cutoff],
        min_train_matches=1,
        verbose=False,
    )

    assert set(truncated["season"]) == {"2016-17"}
    assert full.groupby("season").size().to_dict() == {
        "2016-17": 6,
        "2017-18": 6,
    }
    past = full[full["season"] == "2016-17"].reset_index(drop=True)
    assert past["match_id"].tolist() == truncated["match_id"].tolist()
    assert np.array_equal(
        past[["p_home", "p_draw", "p_away"]].to_numpy(),
        truncated[["p_home", "p_draw", "p_away"]].to_numpy(),
    )


def test_walk_forward_covers_the_expected_seasons() -> None:
    rich = league_frame(start_year=2014, seasons=5, seed=8)
    matches = results_frame(rich)
    quotes = quote_frame(matches)

    probs = walk_forward(
        {"epl": rich}, quotes, matches, min_train_matches=1, verbose=False
    )

    assert list(probs.columns) == PROB_COLUMNS
    assert sorted(probs["season"].unique()) == ["2016-17", "2017-18", "2018-19"]
    assert len(probs) == 3 * 6
    assert probs["model_version"].eq(VERSION).all()
    assert probs["match_id"].is_unique
    assert probs[["p_home", "p_draw", "p_away"]].sum(axis=1).to_numpy() == (
        pytest.approx(np.ones(len(probs)))
    )
    assert (probs[["p_home", "p_draw", "p_away"]].to_numpy() > 0).all()

    expected_ids = set(matches.loc[matches["season"] >= "2016-17", "match_id"])
    assert set(probs["match_id"]) == expected_ids
    assert probs.attrs["match_rate"] == pytest.approx(1.0)
    assert probs.attrs["match_rate_quotes"] == pytest.approx(1.0)
    assert probs.attrs["matched"] == probs.attrs["predicted"] == len(probs)


def test_walk_forward_reports_a_partial_match_rate() -> None:
    rich = league_frame(start_year=2014, seasons=4, seed=9)
    matches = results_frame(rich)
    partial = matches[~matches["season"].eq("2017-18")]

    probs = walk_forward({"epl": rich}, None, partial, min_train_matches=1, verbose=False)

    assert len(probs) == 12
    assert probs.attrs["match_rate"] == pytest.approx(6 / 12)
    assert probs.attrs["matched"] == 6
    assert probs.attrs["match_rate_quotes"] is None


def test_walk_forward_resolves_ids_through_the_fallback_join() -> None:
    rich = league_frame(start_year=2014, seasons=4, seed=10)
    matches = results_frame(rich)
    # A July fixture is labelled with the season that starts in July, but the
    # date-derived label says the season that is ending.
    target = matches.loc[matches["season"] == "2017-18"].index[0]
    july = pd.Timestamp("2017-07-05")
    rich.loc[rich.index[target], "date"] = july
    matches.loc[target, "date"] = july
    matches.loc[target, "match_id"] = (
        f"{matches.loc[target, 'season']}:E0:{july:%Y-%m-%d}:"
        f"{matches.loc[target, 'home_team']}:{matches.loc[target, 'away_team']}"
    )
    derived = (
        f"2016-17:E0:{july:%Y-%m-%d}:"
        f"{matches.loc[target, 'home_team']}:{matches.loc[target, 'away_team']}"
    )

    probs = walk_forward({"epl": rich}, None, matches, min_train_matches=1, verbose=False)

    assert derived not in set(probs["match_id"])
    assert matches.loc[target, "match_id"] in set(probs["match_id"])
    resolved = probs.set_index("match_id").loc[matches.loc[target, "match_id"]]
    assert resolved["season"] == "2017-18"
    assert probs.attrs["match_rate"] == pytest.approx(1.0)


def test_walk_forward_accepts_a_single_league_frame() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=11)
    rich["league"] = "epl"
    matches = results_frame(rich.drop(columns=["league"]))

    from_mapping = walk_forward(
        {"epl": rich.drop(columns=["league"])},
        None,
        matches,
        min_train_matches=1,
        verbose=False,
    )
    from_frame = walk_forward(rich, None, matches, min_train_matches=1, verbose=False)

    assert from_mapping["match_id"].tolist() == from_frame["match_id"].tolist()
    assert from_mapping[PROB_COLUMNS[3:6]].to_numpy() == pytest.approx(
        from_frame[PROB_COLUMNS[3:6]].to_numpy()
    )


def test_run_model_strategy_edges_and_settles_on_the_model() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=12)
    matches = results_frame(rich)
    quotes = quote_frame(matches)
    probs = walk_forward(
        {"epl": rich}, quotes, matches, min_train_matches=1, verbose=False
    )

    spec = StrategySpec(
        name="model value",
        price_book="best",
        edge_threshold=-1.0,
        selection="value",
    )
    bets = run_model_strategy(quotes, matches, probs, spec)

    assert list(bets.columns) == BET_COLUMNS
    assert not bets.empty
    assert set(bets["match_id"]).issubset(set(probs["match_id"]))

    model = probs.set_index("match_id")
    for row in bets.itertuples(index=False):
        model_prob = model.loc[row.match_id, f"p_{row.selection}"]
        assert row.edge == pytest.approx(model_prob - 1.0 / row.entry_odds)
        assert row.sharp_pre_prob == pytest.approx(model_prob)
        assert row.clv_prob == pytest.approx(row.sharp_close_prob - row.entry_prob)
        assert row.selection in ("home", "draw", "away")
        assert row.profit == pytest.approx(
            row.entry_odds - 1.0 if row.won else -1.0
        )

    summary = summarize(bets)
    assert summary["n"] == len(bets)


def test_run_model_strategy_respects_the_edge_threshold() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=13)
    matches = results_frame(rich)
    quotes = quote_frame(matches)
    probs = walk_forward(
        {"epl": rich}, quotes, matches, min_train_matches=1, verbose=False
    )

    loose = run_model_strategy(
        quotes,
        matches,
        probs,
        StrategySpec("loose", "best", -1.0, selection="value"),
    )
    strict = run_model_strategy(
        quotes,
        matches,
        probs,
        StrategySpec("strict", "best", 0.99, selection="value"),
    )
    assert not loose.empty
    assert strict.empty
    assert list(strict.columns) == BET_COLUMNS


def test_run_model_strategy_skips_matches_without_a_sharp_close() -> None:
    rich = league_frame(start_year=2014, seasons=3, seed=14)
    matches = results_frame(rich)
    quotes = quote_frame(matches)
    # Drop Pinnacle's closing quotes: clv_prob becomes unmeasurable.
    quotes = quotes[~((quotes["book"] == "ps") & (quotes["phase"] == "close"))]
    probs = walk_forward(
        {"epl": rich}, quote_frame(matches), matches, min_train_matches=1, verbose=False
    )

    bets = run_model_strategy(
        quotes,
        matches,
        probs,
        StrategySpec("model value", "best", -1.0, selection="value"),
    )
    assert bets.empty
    assert list(bets.columns) == BET_COLUMNS


def test_predict_state_rejects_trainless_cutoff() -> None:
    rich = league_frame(start_year=2014, seasons=1, seed=15)
    with pytest.raises(ValueError):
        fit_poisson_state(rich, rich["date"].min())
