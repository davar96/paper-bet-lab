from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from paperlab.football_eval import (
    BET_COLUMNS,
    StrategySpec,
    fair_probabilities,
    run_strategy,
    summarize,
    walk_forward,
)
from paperlab.football_schema import BOOK_PREFIXES, QUOTE_COLUMNS


def quote(
    match_id: str,
    book: str,
    phase: str,
    home: float,
    draw: float,
    away: float,
    **overrides: object,
) -> dict[str, object]:
    row: dict[str, object] = {
        "match_id": match_id,
        "season": "2023-24",
        "division": "E0",
        "league": "epl",
        "date": pd.Timestamp("2023-08-11"),
        "home_team": "Home",
        "away_team": "Away",
        "home_goals": 2.0,
        "away_goals": 0.0,
        "book": book,
        "phase": phase,
        "odds_home": home,
        "odds_draw": draw,
        "odds_away": away,
    }
    row.update(overrides)
    return row


def make_quotes(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=QUOTE_COLUMNS)


def matches_for(quotes: pd.DataFrame) -> pd.DataFrame:
    return quotes.drop_duplicates("match_id")[["match_id", "home_goals", "away_goals"]]


def test_fair_probabilities_sums_to_one_and_shrinks_longshot() -> None:
    quotes = make_quotes([quote("m1", "ps", "close", 1.20, 6.0, 12.0)])
    power = fair_probabilities(quotes, "ps", "close", "power")
    proportional = fair_probabilities(quotes, "ps", "close", "proportional")

    assert power.index.name == "match_id"
    assert power.index.tolist() == ["m1"]
    assert list(power.columns) == ["p_home", "p_draw", "p_away"]
    assert power.loc["m1"].sum() == pytest.approx(1.0)
    assert proportional.loc["m1"].sum() == pytest.approx(1.0)

    assert power.loc["m1", "p_away"] < proportional.loc["m1", "p_away"]
    assert power.loc["m1", "p_home"] > proportional.loc["m1", "p_home"]


def test_fair_probabilities_missing_book_is_empty() -> None:
    quotes = make_quotes([quote("m1", "b365", "close", 2.0, 3.5, 4.0)])
    frame = fair_probabilities(quotes, "ps", "close")
    assert frame.empty
    assert list(frame.columns) == ["p_home", "p_draw", "p_away"]


def test_best_price_takes_the_max_and_ignores_aggregates() -> None:
    quotes = make_quotes(
        [
            quote("m1", "ps", "pre", 2.00, 3.40, 3.80),
            quote("m1", "b365", "pre", 2.10, 3.30, 3.90),
            quote("m1", "wh", "pre", 2.15, 3.20, 3.60),
            quote("m1", "max", "pre", 2.20, 3.50, 4.50),
            quote("m1", "ps", "close", 1.90, 3.50, 4.00),
        ]
    )
    matches = matches_for(quotes)
    spec = StrategySpec(
        name="longshot",
        price_book="best",
        edge_threshold=-1.0,
        selection="longshot",
    )
    best = run_strategy(quotes, matches, spec)
    assert len(best) == 1
    assert best.loc[0, "selection"] == "away"
    assert best.loc[0, "entry_odds"] == pytest.approx(3.90)
    assert best.loc[0, "book"] == "b365"

    named = run_strategy(quotes, matches, replace(spec, price_book="ps"))
    assert len(named) == 1
    assert named.loc[0, "entry_odds"] == pytest.approx(3.80)
    assert named.loc[0, "book"] == "ps"


def test_edge_threshold_filters_selection() -> None:
    quotes = make_quotes(
        [
            quote("m1", "ps", "pre", 1.85, 3.60, 4.40),
            quote("m1", "ps", "close", 1.80, 3.70, 4.60),
            quote("m1", "b365", "pre", 2.10, 3.30, 3.90),
        ]
    )
    matches = matches_for(quotes)
    spec = StrategySpec(
        name="value",
        price_book="b365",
        edge_threshold=0.0,
        selection="value",
    )
    bets = run_strategy(quotes, matches, spec)
    assert len(bets) == 1
    assert bets.loc[0, "selection"] == "home"
    assert bets.loc[0, "entry_odds"] == pytest.approx(2.10)
    edge = float(bets.loc[0, "edge"])
    assert edge > 0.0

    assert run_strategy(quotes, matches, replace(spec, edge_threshold=edge)).empty
    loose = run_strategy(quotes, matches, replace(spec, edge_threshold=edge - 1e-9))
    assert len(loose) == 1

    assert run_strategy(quotes, matches, replace(spec, min_price=2.2)).empty


def test_profit_sign_and_settlement() -> None:
    def pair(match_id: str, home_goals: float, away_goals: float) -> list[dict]:
        return [
            quote(
                match_id,
                "ps",
                "pre",
                1.80,
                3.60,
                4.50,
                home_goals=home_goals,
                away_goals=away_goals,
            ),
            quote(
                match_id,
                "ps",
                "close",
                1.75,
                3.70,
                4.80,
                home_goals=home_goals,
                away_goals=away_goals,
            ),
        ]

    quotes = make_quotes(pair("m-win", 3.0, 1.0) + pair("m-loss", 0.0, 1.0))
    spec = StrategySpec(
        name="favourite",
        price_book="ps",
        edge_threshold=-0.5,
        selection="favourite",
    )
    bets = run_strategy(quotes, matches_for(quotes), spec).set_index("match_id")
    assert set(bets["selection"]) == {"home"}

    win = bets.loc["m-win"]
    assert bool(win["won"]) is True
    assert win["profit"] == pytest.approx(win["entry_odds"] - 1.0)
    assert win["entry_prob"] == pytest.approx(1.0 / win["entry_odds"])
    assert win["clv_prob"] == pytest.approx(win["sharp_close_prob"] - win["entry_prob"])

    loss = bets.loc["m-loss"]
    assert bool(loss["won"]) is False
    assert loss["profit"] == pytest.approx(-1.0)


def test_summary_clusters_by_match() -> None:
    rows: list[dict[str, object]] = []
    for index, mean in enumerate([0.01, 0.02, 0.03, 0.04, 0.05, 0.06]):
        for won, clv in ((True, mean - 0.005), (False, mean + 0.005)):
            rows.append(
                {
                    "match_id": f"m{index}",
                    "season": "2023-24",
                    "league": "epl",
                    "date": pd.Timestamp("2023-08-11"),
                    "selection": "home",
                    "entry_odds": 2.0,
                    "entry_prob": 0.5,
                    "sharp_pre_prob": 0.5,
                    "sharp_close_prob": 0.5 + clv,
                    "clv_prob": clv,
                    "won": won,
                    "profit": 1.0 if won else -1.0,
                    "book": "ps",
                    "strategy": "test",
                    "edge": 0.0,
                }
            )
    bets = pd.DataFrame(rows, columns=BET_COLUMNS)
    summary = summarize(bets)

    assert summary["n"] == 12
    assert summary["events"] == 6
    assert summary["hit_rate"] == pytest.approx(0.5)
    assert summary["hit_rate_ci"] == pytest.approx((0.5, 0.5))
    assert summary["roi"] == pytest.approx(0.0)

    low, high = summary["clv_mean_ci"]
    naive_low, naive_high = stats.t.interval(
        0.95,
        len(bets) - 1,
        loc=float(bets["clv_prob"].mean()),
        scale=stats.sem(bets["clv_prob"]),
    )
    assert (high - low) > (naive_high - naive_low)
    assert low < summary["clv_mean"] < high
    assert summary["by_season"]["2023-24"]["events"] == 6


def _write_season(tmp_path: Path, season_code: str, year: int) -> Path:
    fixtures = [
        # home win, draw, away win, one header date apart
        (f"11/08/{year}", "Alpha", "Beta", 2, 0),
        (f"12/08/{year}", "Gamma", "Delta", 1, 1),
        (f"13/08/{year}", "Epsilon", "Zeta", 0, 2),
    ]
    rows = []
    for date, home, away, home_goals, away_goals in fixtures:
        rows.append(
            {
                "Div": "E0",
                "Date": date,
                "HomeTeam": home,
                "AwayTeam": away,
                "FTHG": home_goals,
                "FTAG": away_goals,
                "PSH": 1.80,
                "PSD": 3.60,
                "PSA": 4.50,
                "PSCH": 1.75,
                "PSCD": 3.70,
                "PSCA": 4.80,
                "B365H": 1.85,
                "B365D": 3.55,
                "B365A": 4.40,
                "B365CH": 1.80,
                "B365CD": 3.60,
                "B365CA": 4.50,
                "BbMxH": 1.90,
                "BbMxD": 3.70,
                "BbMxA": 4.60,
            }
        )
    path = tmp_path / f"epl_{season_code}.csv"
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")
    return path


def _quotes_from_csv(
    paths: list[Path], league: str = "epl", division: str = "E0"
) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for path in paths:
        code = path.stem.rsplit("_", 1)[1]
        season = f"20{code[:2]}-{code[2:]}"
        raw = pd.read_csv(path, encoding="utf-8-sig")
        dates = pd.to_datetime(raw["Date"], dayfirst=True, format="mixed")
        match_ids = [
            f"{season}:{division}:{date.date().isoformat()}:{home}:{away}"
            for date, home, away in zip(dates, raw["HomeTeam"], raw["AwayTeam"])
        ]
        for book, prefixes in BOOK_PREFIXES.items():
            for phase, columns in (("pre", prefixes[:3]), ("close", prefixes[3:])):
                if not set(columns).issubset(raw.columns):
                    continue
                frames.append(
                    pd.DataFrame(
                        {
                            "match_id": match_ids,
                            "season": season,
                            "division": division,
                            "league": league,
                            "date": dates.to_numpy(),
                            "home_team": raw["HomeTeam"].to_numpy(),
                            "away_team": raw["AwayTeam"].to_numpy(),
                            "home_goals": raw["FTHG"].to_numpy(),
                            "away_goals": raw["FTAG"].to_numpy(),
                            "book": book,
                            "phase": phase,
                            "odds_home": raw[columns[0]].to_numpy(),
                            "odds_draw": raw[columns[1]].to_numpy(),
                            "odds_away": raw[columns[2]].to_numpy(),
                        }
                    )
                )
    return pd.concat(frames, ignore_index=True)[QUOTE_COLUMNS]


def test_end_to_end_synthetic_season_csv(tmp_path: Path) -> None:
    paths = [
        _write_season(tmp_path, "2324", 2023),
        _write_season(tmp_path, "2425", 2024),
    ]
    quotes = _quotes_from_csv(paths)
    assert len(quotes) == 6 * 2 * 2  # matches x books x phases
    matches = matches_for(quotes)

    fair = fair_probabilities(quotes, "ps", "close")
    assert len(fair) == 6
    assert np.allclose(fair.sum(axis=1), 1.0)

    spec = StrategySpec(
        name="favourite_ps",
        price_book="ps",
        edge_threshold=-0.05,
        min_price=1.5,
        max_price=2.0,
        selection="favourite",
    )
    bets = run_strategy(quotes, matches, spec)
    assert len(bets) == 6
    assert bets["match_id"].is_unique
    assert set(bets["selection"]) == {"home"}
    assert set(bets["book"]) == {"ps"}
    assert set(bets["strategy"]) == {"favourite_ps"}
    assert bets.loc[bets["won"], "profit"].tolist() == pytest.approx([0.8, 0.8])
    assert (bets.loc[~bets["won"], "profit"] == -1.0).all()
    assert set(bets["season"]) == {"2023-24", "2024-25"}

    summary = summarize(bets)
    assert summary["n"] == 6
    assert summary["events"] == 6
    assert summary["hit_rate"] == pytest.approx(2 / 6)
    assert summary["clv_mean"] == pytest.approx(float(bets["clv_prob"].mean()))
    assert set(summary["by_season"]) == {"2023-24", "2024-25"}
    assert set(summary["by_league"]) == {"epl"}
    assert set(summary["by_price_bucket"]) == {"1.50-2.00"}
    assert summary["roi_ci"][0] <= summary["roi"] <= summary["roi_ci"][1]

    steps = walk_forward(bets)
    assert [step["season"] for step in steps] == ["2023-24", "2024-25"]
    assert [step["cum_n"] for step in steps] == [3, 6]
    assert steps[0]["cum_profit"] == pytest.approx(
        float(bets.loc[bets["season"] == "2023-24", "profit"].sum())
    )
    assert steps[-1]["cum_profit"] == pytest.approx(float(bets["profit"].sum()))


def test_empty_inputs() -> None:
    quotes = make_quotes([quote("m1", "ps", "close", 2.0, 3.5, 4.0)])
    spec = StrategySpec(name="value", price_book="ps", edge_threshold=0.0)
    bets = run_strategy(quotes, matches_for(quotes), spec)
    assert bets.empty
    assert list(bets.columns) == BET_COLUMNS

    summary = summarize(bets)
    assert summary["n"] == 0
    assert summary["events"] == 0
    assert summary["hit_rate_ci"] is None
    assert walk_forward(bets) == []


def test_expected_roi_own_close_detects_snapshot_mismatch() -> None:
    from paperlab.football_eval import (
        attach_book_close,
        expected_roi,
        expected_roi_own_close,
    )

    # One match, home wins. The sharp book closes tighter than the soft book,
    # so betting the soft book's pre price looks good against the sharp close
    # but is flat against the soft book's own close.
    quotes = make_quotes(
        [
            quote("m1", "ps", "pre", 2.10, 3.40, 3.60),
            quote("m1", "ps", "close", 1.95, 3.55, 4.00),
            quote("m1", "iw", "pre", 2.30, 3.40, 3.60),
            quote("m1", "iw", "close", 2.30, 3.40, 3.60),
        ]
    )
    matches = matches_for(quotes)
    spec = StrategySpec(
        name="v", price_book="iw", edge_threshold=0.0, selection="value"
    )
    bets = run_strategy(quotes, matches, spec)
    assert len(bets) == 1
    sharp = expected_roi(bets)
    own = expected_roi_own_close(bets, quotes)
    assert sharp is not None and own is not None
    # Against the sharp close the bet looks +EV...
    assert sharp > 0.05
    # ...but against Interwetten's own close it is only the book's own margin.
    assert own == pytest.approx(-0.005, abs=0.01)
    assert sharp - own > 0.05

    enriched = attach_book_close(bets, quotes)
    assert enriched["book_close_odds"].iloc[0] == pytest.approx(2.30)


def test_expected_roi_own_close_matches_sharp_for_same_book() -> None:
    from paperlab.football_eval import expected_roi, expected_roi_own_close

    quotes = make_quotes(
        [
            quote("m1", "ps", "pre", 2.00, 3.50, 3.80),
            quote("m1", "ps", "close", 1.90, 3.60, 4.00),
            quote("m2", "ps", "pre", 1.80, 3.60, 4.20),
            quote("m2", "ps", "close", 1.75, 3.70, 4.40),
        ]
    )
    matches = matches_for(quotes)
    spec = StrategySpec(
        name="c", price_book="ps", edge_threshold=-1.0, selection="favourite"
    )
    bets = run_strategy(quotes, matches, spec)
    assert expected_roi(bets) == pytest.approx(expected_roi_own_close(bets, quotes))
