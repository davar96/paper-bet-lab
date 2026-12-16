from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from paperlab import tennis_eval as te
from paperlab.config import AppContext


def workbook_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "Date": "2014-01-06",
        "Tournament": "Sydney",
        "Surface": "Hard",
        "Best of": 3,
        "Comment": "Completed",
        "PSW": 1.5,
        "PSL": 2.6,
        "B365W": 1.55,
        "B365L": 2.5,
    }
    row.update(overrides)
    return row


def test_load_odds_handles_atp_series_and_wta_tier(ctx: AppContext) -> None:
    target = ctx.raw_dir / "tennisdata"
    target.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            workbook_row(
                Winner="Sinner J.",
                Loser="Djokovic N.",
                Series="ATP250",
            )
        ]
    ).to_excel(target / "atp_2014.xlsx", index=False)
    pd.DataFrame(
        [
            workbook_row(
                Winner="Swiatek I.",
                Loser="Sabalenka A.",
                Tier="WTA250",
            )
        ]
    ).to_excel(target / "wta_2014.xlsx", index=False)

    odds = te.load_odds(
        ctx,
        {
            "atp": {"Jannik Sinner", "Novak Djokovic"},
            "wta": {"Iga Swiatek", "Aryna Sabalenka"},
        },
    )

    assert set(odds["tour"]) == {"atp", "wta"}
    atp = odds[odds["tour"] == "atp"].iloc[0]
    wta = odds[odds["tour"] == "wta"].iloc[0]
    assert (atp["winner_name"], atp["loser_name"]) == ("Jannik Sinner", "Novak Djokovic")
    assert atp["series"] == "ATP250"
    assert wta["series"] == "WTA250"
    assert atp["psw"] == pytest.approx(1.5)
    assert wta["psl"] == pytest.approx(2.6)


def match_row(
    date: str,
    winner: str,
    loser: str,
    winner_serve: tuple[float, float, float],
    loser_serve: tuple[float, float, float],
    *,
    surface: str = "Hard",
    best_of: int = 3,
    match_key: int | None = None,
) -> dict[str, object]:
    return {
        "match_key": match_key if match_key is not None else date,
        "date": pd.Timestamp(date),
        "tour": "atp",
        "surface": surface,
        "best_of": best_of,
        "winner_name": winner,
        "loser_name": loser,
        "w_SvGms": winner_serve[0],
        "w_bpFaced": winner_serve[1],
        "w_bpSaved": winner_serve[2],
        "l_SvGms": loser_serve[0],
        "l_bpFaced": loser_serve[1],
        "l_bpSaved": loser_serve[2],
    }


def feature_frame() -> pd.DataFrame:
    rows = [
        match_row(
            "2024-01-01", "Anna Alpha", "Bella Beta", (10, 0, 0), (10, 2, 0), match_key=1
        ),
        match_row(
            "2024-01-10", "Bella Beta", "Anna Alpha", (10, 0, 0), (10, 10, 0), match_key=2
        ),
        match_row(
            "2024-01-18", "Anna Alpha", "Bella Beta", (10, 0, 0), (10, 0, 0), match_key=3
        ),
        match_row(
            "2024-02-01",
            "Anna Alpha",
            "Bella Beta",
            (10, 0, 0),
            (10, 0, 0),
            surface="Clay",
            best_of=5,
            match_key=4,
        ),
        match_row(
            "2024-02-01",
            "Bella Beta",
            "Anna Alpha",
            (10, 0, 0),
            (10, 0, 0),
            surface="Clay",
            match_key=5,
        ),
    ]
    return te.build_feature_rows(pd.DataFrame(rows))


def test_hold_uses_only_prior_matches() -> None:
    features = feature_frame()

    first = features.iloc[0]
    assert first["player_a"] == "Anna Alpha"
    assert first["target"] == 1
    # No history yet: the surface baseline, not the match's own 0-for-0 hold.
    assert first["hold_a_raw"] == pytest.approx(0.80)
    assert first["break_a_raw"] == pytest.approx(0.20)

    # Match 1: Anna held all 10 service games, Bella held 8 of 10.
    second = features.iloc[1]
    assert second["target"] == 0
    assert second["hold_a_raw"] == pytest.approx(1.0)
    assert second["break_a_raw"] == pytest.approx(0.2)
    assert second["hold_b_raw"] == pytest.approx(0.8)
    assert second["break_b_raw"] == pytest.approx(0.0)

    # Match 2 is not in match 2's features: Anna's own 0-for-10 hold would
    # otherwise drag her rate down. Only matches 1 and 2 count, decayed.
    third = features.iloc[2]
    expected_hold = (0.5 ** (17 / 180) * 1.0) / (
        0.5 ** (17 / 180) + 0.5 ** (8 / 180)
    )
    expected_break = (0.5 ** (17 / 180) * 0.2) / (
        0.5 ** (17 / 180) + 0.5 ** (8 / 180)
    )
    assert third["hold_a_raw"] == pytest.approx(expected_hold)
    assert third["break_a_raw"] == pytest.approx(expected_break)
    assert third["hold_a_raw"] < 0.9
    assert third["rest_a"] == pytest.approx(8)
    assert third["matches_7d_a"] == 0
    assert third["matches_14d_a"] == 1


def test_surface_fallback_and_same_day_isolation() -> None:
    features = feature_frame()

    clay = features.iloc[3]
    assert clay["surface"] == "Clay"
    assert clay["surface_change_a"] == 1
    assert clay["best_of5"] == 1
    assert clay["rest_a"] == pytest.approx(14)
    # No clay history: fall back to the all-surface decayed rate, which is the
    # first three matches and nothing from this date.
    expected = (0.5 ** (31 / 180) + 0.5 ** (14 / 180)) / (
        0.5 ** (31 / 180) + 0.5 ** (22 / 180) + 0.5 ** (14 / 180)
    )
    assert clay["hold_a_raw"] == pytest.approx(expected)
    same_day = features.iloc[4]
    assert same_day["hold_a_raw"] == pytest.approx(clay["hold_a_raw"])


def test_join_odds_orients_prices_to_player_a() -> None:
    matches = pd.DataFrame(
        [
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-07-01"),
                "surface": "Grass",
                "winner_name": "Abe Alpha",
                "loser_name": "Zed Zulu",
                "match_key": 1,
            },
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-08-01"),
                "surface": "Hard",
                "winner_name": "Zed Zulu",
                "loser_name": "Abe Alpha",
                "match_key": 2,
            },
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-12-01"),
                "surface": "Hard",
                "winner_name": "Abe Alpha",
                "loser_name": "Zed Zulu",
                "match_key": 3,
            },
        ]
    )
    odds = pd.DataFrame(
        [
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-07-05"),
                "winner_name": "Abe Alpha",
                "loser_name": "Zed Zulu",
                "series": "ATP500",
                "psw": 1.5,
                "psl": 2.6,
                "b365w": 1.55,
                "b365l": 2.5,
            },
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-08-03"),
                "winner_name": "Zed Zulu",
                "loser_name": "Abe Alpha",
                "series": "ATP250",
                "psw": 2.2,
                "psl": 1.7,
                "b365w": 2.1,
                "b365l": 1.75,
            },
        ]
    )
    joined, summary = te.join_odds(matches, odds)

    assert summary["joined"] == 2
    assert summary["orientation_mismatch"] == 0
    # Sackmann's tourney_date leads the match date by a few days.
    assert joined.loc[0, "join_days"] == pytest.approx(4)
    # Tennis-data's winner is player_a here, so prices keep their order...
    assert joined.loc[0, "psw_a"] == pytest.approx(1.5)
    assert joined.loc[0, "psl_a"] == pytest.approx(2.6)
    # ...and flip when the row's player_a lost.
    assert joined.loc[1, "psw_a"] == pytest.approx(1.7)
    assert joined.loc[1, "psl_a"] == pytest.approx(2.2)
    assert joined.loc[1, "b365_a"] == pytest.approx(1.75)
    # The tournament level travels with the prices.
    assert joined.loc[0, "series"] == "ATP500"
    # More than two weeks away from the event window: not joined.
    assert math.isnan(joined.loc[2, "psw_a"])
    assert joined.loc[2, "series"] == ""


def test_join_odds_skips_disagreeing_winners() -> None:
    matches = pd.DataFrame(
        [
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-07-01"),
                "surface": "Grass",
                "winner_name": "Abe Omega",
                "loser_name": "Zed Zulu",
                "match_key": 1,
            }
        ]
    )
    odds = pd.DataFrame(
        [
            {
                "tour": "atp",
                "date": pd.Timestamp("2024-07-02"),
                "winner_name": "Zed Zulu",
                "loser_name": "Abe Omega",
                "psw": 1.5,
                "psl": 2.6,
                "b365w": 1.55,
                "b365l": 2.5,
            }
        ]
    )
    joined, summary = te.join_odds(matches, odds)

    assert summary["orientation_mismatch"] == 1
    assert summary["joined"] == 0
    assert math.isnan(joined.loc[0, "psw_a"])


def test_attach_market_devigs_the_two_way_price() -> None:
    frame = pd.DataFrame(
        {
            "psw_a": [1.5, 2.6, np.nan],
            "psl_a": [2.6, 1.5, 2.0],
        }
    )
    market = te.attach_market(frame)

    assert market["p_close"].iloc[0] == pytest.approx(
        (1 / 1.5) / (1 / 1.5 + 1 / 2.6)
    )
    assert market["p_close"].iloc[0] + market["p_close"].iloc[1] == pytest.approx(1.0)
    assert market["favourite_price"].iloc[0] == pytest.approx(1.5)
    assert math.isnan(market["p_close"].iloc[2])


def _synthetic_guardrail(rng: np.random.Generator, n: int = 4000) -> pd.DataFrame:
    theta = rng.normal(0.0, 1.2, n)
    truth = 1.0 / (1.0 + np.exp(-theta))
    outcome = (rng.uniform(size=n) < truth).astype(float)
    close = 1.0 / (1.0 + np.exp(-(theta + rng.normal(0.0, 0.9, n))))
    model = 1.0 / (1.0 + np.exp(-(theta + rng.normal(0.0, 0.4, n))))
    return pd.DataFrame(
        {
            "target": outcome,
            "p_close": close,
            "p_model": model,
            "overround": 1.02,
            "surface": "Hard",
            "tour": "atp",
            "favourite_price": np.minimum(close, 1 - close),
        }
    )


def test_guardrail_finds_information_in_the_model() -> None:
    frame = _synthetic_guardrail(np.random.default_rng(11))
    result = te._guardrail_frame(frame)

    assert result["coef"] > 0.0
    assert result["ci"][0] > 0.0
    assert result["model_log_loss"] < result["close_log_loss"]


def test_guardrail_rejects_a_noise_model() -> None:
    rng = np.random.default_rng(5)
    frame = _synthetic_guardrail(rng)
    frame["p_model"] = rng.uniform(0.1, 0.9, len(frame))
    result = te._guardrail_frame(frame)

    assert result["ci"][0] < 0.0 < result["ci"][1]


def test_walk_forward_only_predicts_after_the_first_season() -> None:
    rng = np.random.default_rng(3)
    rows = []
    for year, count in ((2023, 40), (2024, 40)):
        block = pd.DataFrame(
            {name: rng.normal(size=count) for name in te.FEATURES}
        )
        block["date"] = pd.Timestamp(f"{year}-06-01") + pd.to_timedelta(
            np.arange(count), unit="D"
        )
        block["tour"] = "atp"
        block["surface"] = "Hard"
        block["target"] = rng.integers(0, 2, count)
        rows.append(block)
    predictions = te.walk_forward(
        pd.concat(rows, ignore_index=True),
        first_season=2023,
        last_season=2024,
        min_train=10,
    )

    assert set(predictions["season"]) == {2024}
    assert predictions["train_n"].iloc[0] == 40
    assert predictions["p_model"].between(0, 1).all()


def soft_row(
    model: float,
    b365_a: float,
    b365_b: float,
    *,
    target: int = 1,
    psw_a: float | None = None,
    psl_a: float | None = None,
    match_key: int = 1,
    series: str = "ATP250",
    season: int = 2024,
) -> dict[str, object]:
    return {
        "match_key": match_key,
        "date": pd.Timestamp("2024-01-01"),
        "season": season,
        "tour": "atp",
        "series": series,
        "surface": "Hard",
        "player_a": "Abe Alpha",
        "player_b": "Zed Zulu",
        "target": target,
        "p_model": model,
        "b365_a": b365_a,
        "b365_b": b365_b,
        "psw_a": b365_a if psw_a is None else psw_a,
        "psl_a": b365_b if psl_a is None else psl_a,
    }


def test_select_bets_triggers_on_the_soft_book_not_pinnacle() -> None:
    frame = pd.DataFrame(
        [
            soft_row(0.60, 2.0, 2.0, target=1, match_key=1),
            soft_row(0.45, 2.0, 2.0, target=0, match_key=2),
            # p * price is exactly 1.0: not strictly above the threshold.
            soft_row(0.50, 2.0, 2.0, target=1, match_key=3),
            # The model sits below Pinnacle's fair 0.61 but above Bet365's
            # 0.50, so the soft-book trigger takes it even though the sharp
            # price says no.
            soft_row(0.55, 2.0, 2.0, target=1, match_key=4, psw_a=1.6, psl_a=2.5),
        ]
    )
    soft = te.attach_soft_book(te.attach_market(frame))
    bets = te.select_bets(soft)

    assert list(bets["match_key"]) == [1, 2, 4]
    assert list(bets["side"]) == ["a", "b", "a"]
    assert bets["won"].tolist() == [True, True, True]
    assert list(bets["profit"]) == [pytest.approx(1.0)] * 3
    assert soft.loc[3, "p_close"] > soft.loc[3, "p_b365"]


def test_pinnacle_control_settles_the_same_bets_at_the_sharp_price() -> None:
    frame = pd.DataFrame(
        [soft_row(0.60, 2.1, 2.0, target=1, psw_a=1.9, psl_a=2.05)]
    )
    soft = te.attach_soft_book(frame)
    soft_book = te.select_bets(soft, "b365")
    sharp = te.select_bets(soft, "ps")

    assert soft_book["price"].iloc[0] == pytest.approx(2.1)
    assert soft_book["profit"].iloc[0] == pytest.approx(1.1)
    assert sharp["price"].iloc[0] == pytest.approx(1.9)
    assert sharp["profit"].iloc[0] == pytest.approx(0.9)


def test_summarize_bets_reports_roi_se_and_mean_edge() -> None:
    bets = pd.DataFrame(
        {
            "profit": [1.0, -1.0, -1.0, 0.5],
            "won": [True, False, False, True],
            "edge": [0.10, 0.20, 0.30, 0.05],
            "price": [2.0, 2.0, 2.0, 1.5],
            "model_prob": [0.6, 0.4, 0.4, 0.4],
            "fair_prob": [0.5, 0.2, 0.1, 0.35],
        }
    )
    summary = te.summarize_bets(bets)

    assert summary["n"] == 4
    assert summary["roi"] == pytest.approx(-0.125)
    assert summary["hit_rate"] == pytest.approx(0.5)
    assert summary["se"] == pytest.approx(np.std([1.0, -1.0, -1.0, 0.5], ddof=1) / 2)
    assert summary["mean_edge_pp"] == pytest.approx(16.25)


@pytest.mark.parametrize(
    ("series", "level"),
    [
        ("ATP250", "250"),
        ("ATP500", "500"),
        ("Masters 1000", "1000"),
        ("Grand Slam", "Grand Slam"),
        ("Masters Cup", "Finals"),
        ("WTA1000", "1000"),
        ("WTA500", "500"),
        ("WTA250", "250"),
        # Corrupted tier text seen in a handful of WTA rows.
        ("WTA252", "250"),
        ("WTA276", "250"),
        ("International", "250"),
        ("Premier", "Premier"),
        ("Tour Championships", "Finals"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_tournament_level_mapping(series: object, level: str) -> None:
    assert te.tournament_level(series) == level


def test_evaluate_roi_reports_coverage_and_pinnacle_absent_subset() -> None:
    frame = te.attach_market(
        pd.DataFrame(
            [
                soft_row(0.60, 2.0, 2.0, target=1, match_key=1),
                soft_row(
                    0.60,
                    2.0,
                    2.0,
                    target=1,
                    match_key=2,
                    psw_a=np.nan,
                    psl_a=np.nan,
                ),
            ]
        )
    )
    roi = te.evaluate_roi(frame)

    assert roi["coverage"]["n"] == 2
    assert roi["coverage"]["b365_both"] == 2
    assert roi["coverage"]["pinnacle_both"] == 1
    assert roi["coverage"]["b365_only"] == 1
    assert roi["b365"]["all"]["n"] == 2
    assert roi["b365"]["by_level"]["250"]["n"] == 2
    assert roi["b365_pinnacle_absent"]["n"] == 1
    assert roi["pinnacle_control"]["all"]["n"] == 1
