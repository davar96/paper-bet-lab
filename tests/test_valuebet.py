from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import numpy as np
import pandas as pd
import pytest

import paperlab.sharp as sharp_module
import paperlab.unibet_scan as unibet_scan_module
import paperlab.valuebet as valuebet_module
from paperlab.cli import cmd_valuebet_close, cmd_valuebet_scan
from paperlab.football_eval import fair_probabilities
from paperlab.sharp import parse_scores
from paperlab.unibet import BASE_URL as UNIBET_BASE_URL
from paperlab.valuebet import (
    CANDIDATE_COLUMNS,
    UNIBET_BOOK,
    _is_simulated,
    _read_table,
    build_candidates,
    close_events,
    close_market_keys,
    close_targets,
    closing_price,
    credit_summary,
    devig_power,
    is_value,
    margin_for,
    margin_series,
    measured_margins,
    pending_settlement,
    report,
    settle_from_scores,
    store_candidates,
    store_capture,
    store_closes,
    store_margins,
    store_quotes,
    unibet_closes,
    unibet_closing_price,
)

CAPTURED = datetime(2026, 10, 31, 12, 0, tzinfo=timezone.utc)
KICKOFF = "2026-10-31T19:45:00Z"
NOW = datetime(2026, 10, 31, 12, 0, tzinfo=timezone.utc)
PAST = "2020-01-01T12:00:00Z"

UNIBET_ROWS = [
    ("home", "OT_ONE", 1.63),
    ("draw", "OT_CROSS", 4.10),
    ("away", "OT_TWO", 6.00),
]


def unibet_frame(
    event_id: str = "u1",
    event_name: str = "Anderlecht - Westerlo",
    country: str = "Belgium",
    competition: str = "First Division A",
    kickoff: str = KICKOFF,
    prices: tuple[tuple[str, str, float], ...] = tuple(UNIBET_ROWS),
) -> pd.DataFrame:
    rows = [
        {
            "sport": "football",
            "event_id": event_id,
            "event_name": event_name,
            "start_time": kickoff,
            "country": country,
            "competition": competition,
            "market": "Full Time",
            "market_type": "Match",
            "n_outcomes": 3,
            "selection": selection,
            "selection_type": role,
            "price": price,
            "status": "OPEN",
        }
        for selection, role, price in prices
    ]
    return pd.DataFrame(rows)


def quote_frame(
    event_id: str = "s1",
    home: str = "Anderlecht",
    away: str = "Westerlo",
    prices: tuple[float, float, float] = (1.70, 3.80, 5.20),
    commence: str = KICKOFF,
    bookmaker: str = "pinnacle",
    captured_at: datetime = CAPTURED,
    sport_key: str = "soccer_belgium_first_div",
) -> pd.DataFrame:
    selections = [(home, prices[0]), ("Draw", prices[1]), (away, prices[2])]
    return pd.DataFrame(
        [
            {
                "event_id": event_id,
                "sport_key": sport_key,
                "league": None,
                "home": home,
                "away": away,
                "commence_time": commence,
                "bookmaker": bookmaker,
                "market_key": "h2h",
                "line": np.nan,
                "selection": selection,
                "price": price,
                "captured_at": captured_at,
            }
            for selection, price in selections
        ]
    )


def candidate(
    event_id: str = "s1",
    *,
    market: str = "h2h",
    selection: str = "Anderlecht",
    kickoff: str = KICKOFF,
    price: float = 1.90,
    is_value: bool = True,
    competition: str = "First Division A",
    home: str = "Anderlecht",
    away: str = "Westerlo",
) -> dict:
    return {
        "event_id": event_id,
        "sport": "football",
        "competition": competition,
        "home": home,
        "away": away,
        "start_time": kickoff,
        "market": market,
        "selection": selection,
        "unibet_price": price,
        "p_fair": 0.60,
        "edge": 0.14,
        "margin": 0.0111,
        "threshold": 0.0211,
        "is_value": is_value,
        "captured_at": CAPTURED,
    }


def candidate_frame(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=CANDIDATE_COLUMNS)


def three_way_rows(
    event_id: str,
    prices: tuple[float | None, float | None, float | None],
    *,
    country: str = "Belgium",
    competition: str = "First Division A",
    statuses: tuple[str, str, str] = ("OPEN", "OPEN", "OPEN"),
) -> list[dict]:
    roles = (("1", "OT_ONE"), ("X", "OT_CROSS"), ("2", "OT_TWO"))
    return [
        {
            "sport": "football",
            "event_id": event_id,
            "event_name": f"Side{event_id}A - Side{event_id}B",
            "start_time": KICKOFF,
            "country": country,
            "competition": competition,
            "market": "Full Time",
            "market_type": "Match",
            "n_outcomes": 3,
            "selection": selection,
            "selection_type": role,
            "price": price,
            "line": np.nan,
            "status": status,
        }
        for (selection, role), price, status in zip(roles, prices, statuses)
    ]


def margin_frame(*events, captured: datetime = CAPTURED) -> pd.DataFrame:
    frames = [
        event if isinstance(event, pd.DataFrame) else pd.DataFrame(event)
        for event in events
    ]
    frame = pd.concat(frames, ignore_index=True)
    frame.attrs["captured_at"] = captured.isoformat()
    return frame


def totals_unibet_frame(
    lines: tuple[float | None, ...] = (2.5,),
    *,
    over: float = 2.10,
    under: float = 1.80,
    event_id: str = "u1",
) -> pd.DataFrame:
    rows = [
        {
            "sport": "football",
            "event_id": event_id,
            "event_name": "Anderlecht - Westerlo",
            "start_time": KICKOFF,
            "country": "Belgium",
            "competition": "First Division A",
            "market": "Total Goals",
            "market_type": "Over/Under",
            "n_outcomes": 2,
            "selection": selection,
            "selection_type": role,
            "price": price,
            "line": line,
            "status": "OPEN",
        }
        for line in lines
        for selection, role, price in (
            ("Over", "OT_OVER", over),
            ("Under", "OT_UNDER", under),
        )
    ]
    return pd.DataFrame(rows)


def totals_quote_frame(
    lines: tuple[float, ...] = (2.5,),
    *,
    over: float = 1.95,
    under: float = 1.90,
) -> pd.DataFrame:
    rows = [
        {
            "event_id": "s1",
            "sport_key": "soccer_belgium_first_div",
            "league": None,
            "home": "Anderlecht",
            "away": "Westerlo",
            "commence_time": KICKOFF,
            "bookmaker": "pinnacle",
            "market_key": "totals",
            "line": line,
            "selection": selection,
            "price": price,
            "captured_at": CAPTURED,
        }
        for line in lines
        for selection, price in (("Over", over), ("Under", under))
    ]
    return pd.DataFrame(rows)


def at(minutes: int) -> str:
    return (NOW + timedelta(minutes=minutes)).isoformat()


def score(
    event_id: str = "s1",
    *,
    completed: bool = True,
    home: str = "Anderlecht",
    away: str = "Westerlo",
    home_score: int | None = 2,
    away_score: int | None = 1,
) -> dict:
    return {
        "event_id": event_id,
        "sport_key": "soccer_belgium_first_div",
        "commence_time": PAST,
        "completed": completed,
        "home": home,
        "away": away,
        "home_score": home_score,
        "away_score": away_score,
    }


def test_devig_power_sums_to_one_for_two_and_three_way() -> None:
    three = devig_power([2.00, 3.60, 4.40])
    two = devig_power([1.80, 2.10])
    assert three is not None and two is not None
    assert sum(three) == pytest.approx(1.0)
    assert sum(two) == pytest.approx(1.0)


def test_devig_power_matches_football_eval_on_three_way() -> None:
    prices = (1.70, 3.80, 5.20)
    frame = pd.DataFrame(
        [
            {
                "match_id": "m1",
                "book": "ps",
                "phase": "close",
                "odds_home": prices[0],
                "odds_draw": prices[1],
                "odds_away": prices[2],
            }
        ]
    )
    reference = fair_probabilities(frame, "ps", "close", method="power")
    expected = reference.loc["m1", ["p_home", "p_draw", "p_away"]].to_numpy()
    assert np.allclose(devig_power(prices), expected, atol=1e-9)


def test_devig_power_rejects_impossible_prices() -> None:
    assert devig_power([1.0, 1.0, 1.0]) is None
    assert devig_power([]) is None
    assert devig_power([np.nan, 2.0]) is None


@pytest.mark.parametrize(
    "edge,margin,cushion,expected",
    [
        (0.02, 0.0242, 0.01, False),
        (0.0342, 0.0242, 0.01, True),
        (0.0341, 0.0242, 0.01, False),
        (0.05, 0.0242, 0.0, True),
    ],
)
def test_is_value_boundary(edge, margin, cushion, expected) -> None:
    assert is_value(edge, margin, cushion) is expected


def test_margin_for_known_and_unknown_competitions() -> None:
    assert margin_for("Belgium First Div") < margin_for("Somewhere Obscure")
    assert margin_for("Totally Unknown League") == margin_for(None)
    assert 0.0 < margin_for("Totally Unknown League") < 0.2


def test_margin_for_prefers_a_measured_override() -> None:
    measured = {"First Division A": 0.0085}
    assert margin_for("First Division A", "Belgium") == pytest.approx(0.0111)
    assert margin_for(
        "First Division A", "Belgium", measured
    ) == pytest.approx(0.0085)
    assert margin_for("Premier League", "England", measured) == pytest.approx(
        0.0242
    )
    assert margin_for("Totally Unknown League", None, measured) == margin_for(
        "Totally Unknown League"
    )


def test_store_margins_records_the_median_1x2_overround(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    first = (1.90, 3.50, 4.20)
    second = (2.10, 3.40, 3.90)
    suspended = three_way_rows(
        "u3", (2.00, 3.30, None), statuses=("OPEN", "OPEN", "SUSPENDED")
    )
    unpriced = three_way_rows("u4", (2.00, 3.30, None))
    frame = margin_frame(
        three_way_rows("u1", first),
        three_way_rows("u2", second),
        suspended,
        unpriced,
    )

    assert store_margins(frame, ctx) == 1
    assert store_margins(frame, ctx) == 0

    series = margin_series(ctx)
    assert len(series) == 1
    row = series.iloc[0]
    overrounds = [1 / 1.90 + 1 / 3.50 + 1 / 4.20, 1 / 2.10 + 1 / 3.40 + 1 / 3.90]
    median = float(np.median(overrounds))
    assert row["sport"] == "football"
    assert row["competition"] == "First Division A"
    assert row["captures"] == 1
    assert row["events"] == 2
    assert row["median_overround"] == pytest.approx(median)
    assert row["margin"] == pytest.approx((median - 1) / 3)


def test_store_margins_ignores_a_frame_without_a_full_time_market(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    assert store_margins(pd.DataFrame(), ctx) == 0
    frame = margin_frame(totals_unibet_frame())
    assert store_margins(frame, ctx) == 0
    assert margin_series(ctx).empty


def test_margin_observations_accumulate_and_are_idempotent_per_hour(
    tmp_path,
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    first = margin_frame(
        three_way_rows("u1", (1.90, 3.50, 4.20)),
        three_way_rows("u2", (1.95, 3.45, 4.10)),
        captured=datetime(2026, 10, 31, 10, tzinfo=timezone.utc),
    )
    second = margin_frame(
        three_way_rows("u3", (2.10, 3.40, 3.90)),
        three_way_rows("u4", (1.85, 3.60, 4.40)),
        captured=datetime(2026, 10, 31, 11, tzinfo=timezone.utc),
    )
    assert store_margins(first, ctx) == 1
    assert store_margins(first, ctx) == 0
    assert store_margins(second, ctx) == 1

    row = margin_series(ctx).iloc[0]
    assert row["captures"] == 2
    assert row["events"] == 4
    medians = [
        np.median([1 / 1.90 + 1 / 3.50 + 1 / 4.20, 1 / 1.95 + 1 / 3.45 + 1 / 4.10]),
        np.median([1 / 2.10 + 1 / 3.40 + 1 / 3.90, 1 / 1.85 + 1 / 3.60 + 1 / 4.40]),
    ]
    assert row["median_overround"] == pytest.approx(float(np.median(medians)))


def test_measured_margins_waits_for_an_adequate_sample(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    frame = margin_frame(
        three_way_rows("u1", (1.90, 3.50, 4.20)),
        three_way_rows("u2", (1.95, 3.45, 4.10)),
        three_way_rows("u3", (2.10, 3.40, 3.90)),
    )
    assert store_margins(frame, ctx) == 1
    median = float(
        np.median(
            [
                1 / 1.90 + 1 / 3.50 + 1 / 4.20,
                1 / 1.95 + 1 / 3.45 + 1 / 4.10,
                1 / 2.10 + 1 / 3.40 + 1 / 3.90,
            ]
        )
    )
    expected = (median - 1.0) / 3.0

    assert measured_margins(ctx) == {}
    assert measured_margins(ctx, min_events=4) == {}
    assert measured_margins(ctx, min_events=3) == pytest.approx(
        {"First Division A": expected}
    )


def test_measured_margins_keeps_competitions_apart(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    frame = margin_frame(
        three_way_rows("u1", (1.90, 3.50, 4.20), competition="Premier League"),
        three_way_rows("u2", (1.95, 3.45, 4.10), competition="Premier League"),
        three_way_rows("u3", (2.10, 3.40, 3.90)),
    )
    store_margins(frame, ctx)
    overrounds = [1 / 1.90 + 1 / 3.50 + 1 / 4.20, 1 / 1.95 + 1 / 3.45 + 1 / 4.10]

    margins = measured_margins(ctx, min_events=2)
    assert set(margins) == {"Premier League"}
    assert margins["Premier League"] == pytest.approx(
        (float(np.median(overrounds)) - 1.0) / 3.0
    )


@pytest.mark.parametrize(
    "values,simulated",
    [
        (("Chelsea (drksd3) v Newcastle (hat1ko)", "", ""), True),
        (("Arsenal - Tottenham", "|Esports Football|", "eSports Battle"), True),
        (("Real Madrid (Kerych) - Fenerbahce (BUFF)", "", ""), True),
        (("Anderlecht - Westerlo", "Belgium", "First Division A"), False),
        (("Standard de Liège - Kortrijk", "Belgium", "First Division A"), False),
    ],
)
def test_is_simulated_separates_esports_from_football(values, simulated) -> None:
    assert _is_simulated(*values) is simulated


def test_build_candidates_computes_edge_and_flags_value() -> None:
    candidates = build_candidates(
        unibet_frame(), quote_frame(), cushion=0.01, captured_at=CAPTURED
    )
    assert len(candidates) == 3
    home = candidates[candidates["selection"] == "Anderlecht"].iloc[0]
    fair = devig_power((1.70, 3.80, 5.20))
    assert home["p_fair"] == pytest.approx(fair[0])
    assert home["edge"] == pytest.approx(1.63 * fair[0] - 1)
    assert bool(home["is_value"]) == is_value(
        float(home["edge"]), float(home["margin"]), 0.01
    )
    away = candidates[candidates["selection"] == "Westerlo"].iloc[0]
    assert bool(away["is_value"]) is True


def test_build_candidates_reports_unmatched_events() -> None:
    frame = pd.concat(
        [
            unibet_frame(event_id="u1"),
            unibet_frame(
                event_id="u2",
                event_name="Nowhere Town - Nobody FC",
            ),
        ],
        ignore_index=True,
    )
    candidates = build_candidates(frame, quote_frame(), captured_at=CAPTURED)
    stats = candidates.attrs["stats"]
    assert stats["unibet_events"] == 2
    assert stats["matched_events"] == 1
    assert stats["unmatched_events"] == 1


def test_build_candidates_requires_a_pinnacle_quote() -> None:
    candidates = build_candidates(
        unibet_frame(),
        quote_frame(bookmaker="bet365"),
        captured_at=CAPTURED,
    )
    assert candidates.empty
    assert candidates.attrs["stats"]["matched_events"] == 1


def test_build_candidates_ignores_a_different_day() -> None:
    candidates = build_candidates(
        unibet_frame(),
        quote_frame(commence="2026-11-02T19:45:00Z"),
        captured_at=CAPTURED,
    )
    assert candidates.empty


def test_build_candidates_uses_a_measured_margin_and_records_its_source() -> None:
    measured = {"First Division A": 0.0085}
    candidates = build_candidates(
        unibet_frame(),
        quote_frame(),
        cushion=0.01,
        captured_at=CAPTURED,
        margin_overrides=measured,
    )
    assert len(candidates) == 3
    assert set(candidates["margin_source"]) == {"measured"}
    assert np.allclose(candidates["margin"], 0.0085)
    assert np.allclose(candidates["threshold"], 0.0185)
    assert bool(candidates["is_value"].iloc[0]) is is_value(
        float(candidates["edge"].iloc[0]), 0.0085, 0.01
    )

    fallback = build_candidates(
        unibet_frame(),
        quote_frame(),
        cushion=0.01,
        captured_at=CAPTURED,
        margin_overrides={"Some Other League": 0.0085},
    )
    assert set(fallback["margin_source"]) == {"table"}
    assert np.allclose(
        fallback["margin"], margin_for("First Division A", "Belgium")
    )

    without = build_candidates(
        unibet_frame(), quote_frame(), cushion=0.01, captured_at=CAPTURED
    )
    assert set(without["margin_source"]) == {"table"}


def test_a_2_5_unibet_total_never_matches_a_2_75_pinnacle_line() -> None:
    mismatched = build_candidates(
        totals_unibet_frame((2.5,)),
        totals_quote_frame((2.75,)),
        captured_at=CAPTURED,
    )
    assert mismatched.empty
    assert mismatched.attrs["stats"]["markets_without_sharp"] == 1

    matched = build_candidates(
        totals_unibet_frame((2.5,)),
        totals_quote_frame((2.5,)),
        captured_at=CAPTURED,
    )
    assert len(matched) == 2
    assert list(matched["market"]) == ["totals 2.5", "totals 2.5"]
    assert set(matched["selection"]) == {"Over", "Under"}


def test_each_unibet_totals_line_matches_only_its_own_sharp_line() -> None:
    candidates = build_candidates(
        totals_unibet_frame((2.5, 2.75)),
        totals_quote_frame((2.5, 2.75)),
        captured_at=CAPTURED,
    )
    assert len(candidates) == 4
    assert sorted(candidates["market"]) == [
        "totals 2.5",
        "totals 2.5",
        "totals 2.75",
        "totals 2.75",
    ]

    one_sided = build_candidates(
        totals_unibet_frame((2.5, 2.75)),
        totals_quote_frame((2.5,)),
        captured_at=CAPTURED,
    )
    assert len(one_sided) == 2
    assert set(one_sided["market"]) == {"totals 2.5"}


def test_a_totals_selection_without_a_line_is_dropped() -> None:
    candidates = build_candidates(
        totals_unibet_frame((None,)),
        totals_quote_frame((2.5,)),
        captured_at=CAPTURED,
    )
    assert candidates.empty
    assert candidates.attrs["stats"]["markets_without_line"] == 1


def test_store_is_idempotent(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    candidates = build_candidates(unibet_frame(), quote_frame(), captured_at=CAPTURED)
    quotes = quote_frame()
    assert store_quotes(quotes, ctx) == 3
    assert store_quotes(quotes, ctx) == 0
    assert store_candidates(candidates, ctx) == 3
    assert store_candidates(candidates, ctx) == 0


def test_closing_price_takes_the_last_row_before_kickoff(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    early = quote_frame(prices=(1.80, 3.70, 5.00), captured_at=datetime(2026, 10, 31, 10, tzinfo=timezone.utc))
    late = quote_frame(prices=(1.70, 3.80, 5.20), captured_at=datetime(2026, 10, 31, 19, tzinfo=timezone.utc))
    during = quote_frame(prices=(2.50, 3.20, 2.90), captured_at=datetime(2026, 10, 31, 20, tzinfo=timezone.utc))
    for frame in (early, late, during):
        store_quotes(frame, ctx)
    closes = closing_price(ctx)
    assert len(closes) == 3
    home = closes[closes["selection"] == "Anderlecht"].iloc[0]
    assert home["price"] == pytest.approx(1.70)


def test_report_measures_clv_on_value_bets(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    candidates = build_candidates(
        unibet_frame(), quote_frame(prices=(1.70, 3.80, 5.20)), captured_at=CAPTURED
    )
    store_candidates(candidates, ctx)
    store_quotes(
        quote_frame(prices=(1.55, 3.90, 6.50), captured_at=datetime(2026, 10, 31, 19, tzinfo=timezone.utc)),
        ctx,
    )
    payload = report(ctx)
    assert payload["candidates"] == 3
    assert payload["value"] >= 1
    assert payload["by_competition"]
    for row in payload["by_competition"].values():
        assert "clv_prob" in row and "clv_price" in row


def test_report_without_data_is_empty(tmp_path) -> None:
    payload = report(SimpleNamespace(root=tmp_path))
    assert payload["candidates"] == 0
    assert payload["value"] == 0


def test_parse_scores_flattens_events() -> None:
    payload = [
        {
            "id": "s1",
            "sport_key": "soccer_epl",
            "commence_time": "2026-10-31T15:00:00Z",
            "completed": True,
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "scores": [
                {"name": "Arsenal", "score": "2"},
                {"name": "Chelsea", "score": "0"},
            ],
        },
        {
            "id": "s2",
            "sport_key": "soccer_epl",
            "commence_time": "2026-11-01T15:00:00Z",
            "completed": False,
            "home_team": "Everton",
            "away_team": "Fulham",
            "scores": None,
        },
    ]
    rows = parse_scores(payload, sport_key="soccer_epl")
    assert rows[0] == {
        "event_id": "s1",
        "sport_key": "soccer_epl",
        "commence_time": "2026-10-31T15:00:00+00:00",
        "completed": True,
        "home": "Arsenal",
        "away": "Chelsea",
        "home_score": 2,
        "away_score": 0,
    }
    assert rows[1]["completed"] is False
    assert rows[1]["home_score"] is None
    assert rows[1]["away_score"] is None


def test_parse_scores_keeps_a_nil_nil_as_zero() -> None:
    payload = [
        {
            "id": "s1",
            "completed": True,
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "scores": [
                {"name": "Arsenal", "score": "0"},
                {"name": "Chelsea", "score": "0"},
            ],
        }
    ]
    rows = parse_scores(payload, sport_key="soccer_epl")
    assert rows[0]["home_score"] == 0
    assert rows[0]["away_score"] == 0


def test_close_targets_window_boundaries(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    ctx = SimpleNamespace(root=tmp_path)
    timings = {"e29": 29, "e30": 30, "e119": 119, "e120": 120, "e121": 121}
    store_candidates(
        candidate_frame(
            *[
                candidate(event_id=event_id, kickoff=at(minutes))
                for event_id, minutes in timings.items()
            ]
        ),
        ctx,
    )
    store_quotes(
        pd.concat(
            [
                quote_frame(
                    event_id=event_id,
                    commence=at(minutes),
                    sport_key=f"soccer_{event_id}",
                )
                for event_id, minutes in timings.items()
            ],
            ignore_index=True,
        ),
        ctx,
    )
    assert close_targets(ctx, max_minutes=120) == [
        "soccer_e30",
        "soccer_e119",
        "soccer_e120",
    ]


def test_close_targets_skips_an_event_that_already_has_a_close(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(candidate(event_id="e60", kickoff=at(60))), ctx
    )
    store_quotes(
        quote_frame(
            event_id="e60", commence=at(60), sport_key="soccer_e60"
        ),
        ctx,
    )
    assert close_targets(ctx) == ["soccer_e60"]
    store_closes(
        quote_frame(
            event_id="e60", commence=at(60), sport_key="soccer_e60"
        ),
        ctx,
    )
    assert close_targets(ctx) == []


def test_close_targets_ignores_non_value_and_future_bets(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(
                event_id="e60", kickoff=at(60), is_value=False, selection="Westerlo"
            ),
            candidate(event_id="e400", kickoff=at(400), selection="Westerlo"),
        ),
        ctx,
    )
    store_quotes(
        pd.concat(
            [
                quote_frame(
                    event_id="e60", commence=at(60), sport_key="soccer_e60"
                ),
                quote_frame(
                    event_id="e400", commence=at(400), sport_key="soccer_e400"
                ),
            ],
            ignore_index=True,
        ),
        ctx,
    )
    assert close_targets(ctx) == []


def test_closing_price_prefers_stored_closes(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    quote_time = datetime(2026, 10, 31, 18, 0, tzinfo=timezone.utc)
    close_time = datetime(2026, 10, 31, 19, 0, tzinfo=timezone.utc)
    store_quotes(
        quote_frame(event_id="s1", prices=(1.70, 3.80, 5.20), captured_at=quote_time),
        ctx,
    )
    store_quotes(
        quote_frame(event_id="s2", prices=(2.00, 3.40, 3.90), captured_at=quote_time),
        ctx,
    )
    store_closes(
        quote_frame(event_id="s1", prices=(1.55, 4.10, 6.00), captured_at=close_time),
        ctx,
    )
    closes = closing_price(ctx, before={"s1": KICKOFF, "s2": KICKOFF})
    selected = closes.set_index(["event_id", "selection"])["price"]
    assert selected[("s1", "Anderlecht")] == pytest.approx(1.55)
    assert selected[("s2", "Anderlecht")] == pytest.approx(2.00)
    assert len(closes) == 6


def test_store_closes_is_idempotent_in_one_hour(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    frame = quote_frame(captured_at=datetime(2026, 10, 31, 19, 0, tzinfo=timezone.utc))
    assert store_closes(frame, ctx) == 3
    assert store_closes(frame, ctx) == 0


def test_store_closes_can_be_limited_to_the_targeted_events(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    frame = pd.concat(
        [
            quote_frame(event_id="s1"),
            quote_frame(event_id="s2"),
        ],
        ignore_index=True,
    )
    assert store_closes(frame, ctx, event_ids={"s1"}) == 3
    stored = _read_table(ctx, "closes")
    assert set(stored["event_id"]) == {"s1"}


def test_pending_settlement_selects_past_unsettled_value_bets(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(event_id="past", kickoff=PAST),
            candidate(event_id="lost-value", kickoff=PAST, is_value=False),
            candidate(event_id="future", kickoff="2099-01-01T12:00:00Z"),
        ),
        ctx,
    )
    store_quotes(quote_frame(event_id="past", commence=PAST), ctx)
    pending = pending_settlement(ctx)
    assert list(pending["event_id"]) == ["past"]
    assert pending["sport_key"].tolist() == ["soccer_belgium_first_div"]
    assert settle_from_scores([score(event_id="past")], ctx) == 1
    assert pending_settlement(ctx).empty


@pytest.mark.parametrize(
    "selection,home_score,away_score,expected",
    [
        ("Anderlecht", 2, 1, "won"),
        ("Westerlo", 0, 3, "won"),
        ("Draw", 1, 1, "won"),
        ("Anderlecht", 0, 1, "lost"),
        ("Westerlo", 2, 1, "lost"),
        ("Draw", 2, 1, "lost"),
    ],
)
def test_settle_h2h(
    tmp_path, selection, home_score, away_score, expected
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(candidate(selection=selection, price=3.50, kickoff=PAST)),
        ctx,
    )
    assert (
        settle_from_scores(
            [score(home_score=home_score, away_score=away_score)], ctx
        )
        == 1
    )
    row = _read_table(ctx, "value_candidates").iloc[0]
    assert row["result"] == expected
    payout = 3.50 if expected == "won" else 0.0
    assert row["payout"] == pytest.approx(payout)
    assert row["profit"] == pytest.approx(payout - 1.0)


@pytest.mark.parametrize(
    "line,selection,home_score,away_score,expected,payout",
    [
        (2.5, "Over", 2, 1, "won", 2.10),
        (2.5, "Under", 1, 1, "won", 2.10),
        (3, "Over", 2, 1, "push", 1.0),
        (3, "Under", 2, 1, "push", 1.0),
        (2.5, "Over", 1, 0, "lost", 0.0),
        (2.5, "Under", 2, 1, "lost", 0.0),
    ],
)
def test_settle_totals(
    tmp_path, line, selection, home_score, away_score, expected, payout
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(
                market=f"totals {line:g}",
                selection=selection,
                price=2.10,
                kickoff=PAST,
            )
        ),
        ctx,
    )
    assert (
        settle_from_scores(
            [score(home_score=home_score, away_score=away_score)], ctx
        )
        == 1
    )
    row = _read_table(ctx, "value_candidates").iloc[0]
    assert row["result"] == expected
    assert row["payout"] == pytest.approx(payout)
    assert row["profit"] == pytest.approx(payout - 1.0)


@pytest.mark.parametrize(
    "entry",
    [
        score(completed=False),
        score(home_score=None),
        score(away_score=None),
    ],
)
def test_settlement_leaves_unfinished_or_unscored_events_pending(
    tmp_path, entry
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(candidate_frame(candidate(kickoff=PAST)), ctx)
    assert settle_from_scores([entry], ctx) == 0
    row = _read_table(ctx, "value_candidates").iloc[0]
    assert pd.isna(row["result"])


def test_settlement_ignores_an_event_without_a_score_entry(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(candidate_frame(candidate(kickoff=PAST)), ctx)
    assert settle_from_scores([score(event_id="other")], ctx) == 0


def test_settlement_is_idempotent(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(candidate(kickoff=PAST), candidate(event_id="s2", kickoff=PAST)),
        ctx,
    )
    scores = [score(), score(event_id="s2", home_score=0, away_score=1)]
    assert settle_from_scores(scores, ctx) == 2
    assert settle_from_scores(scores, ctx) == 0
    settled = _read_table(ctx, "value_candidates")
    assert settled["result"].notna().all()
    assert settled["settled_at"].notna().all()


def test_store_capture_and_credit_summary(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_capture(ctx, "close", ["a", "b"], "h2h", 2, 480)
    store_capture(ctx, "settle", "a", "scores", 2, 478)
    summary = credit_summary(ctx)
    assert summary["captures"] == 2
    assert summary["spent"] == {"close": 2, "settle": 2}
    assert summary["spent_total"] == 4
    assert summary["remaining"] == 478
    assert summary["days"] == 30


def test_credit_summary_ignores_captures_outside_the_window(
    tmp_path, monkeypatch
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    monkeypatch.setattr(
        valuebet_module, "_now", lambda: NOW - timedelta(days=60)
    )
    store_capture(ctx, "close", "a", "h2h", 6, 494)
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    store_capture(ctx, "settle", "a", "scores", 2, 488)
    summary = credit_summary(ctx, days=30)
    assert summary["spent"] == {"settle": 2}
    assert summary["spent_total"] == 2
    assert summary["remaining"] == 488


def test_migration_adds_settlement_columns_to_a_legacy_db(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    path = tmp_path / "data" / "unibet_scan.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE value_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_key TEXT NOT NULL UNIQUE,
                captured_at TEXT NOT NULL,
                event_id TEXT NOT NULL,
                sport TEXT NOT NULL,
                competition TEXT,
                home TEXT,
                away TEXT,
                start_time TEXT,
                market TEXT NOT NULL,
                selection TEXT NOT NULL,
                unibet_price REAL NOT NULL,
                p_fair REAL NOT NULL,
                edge REAL NOT NULL,
                margin REAL NOT NULL,
                threshold REAL NOT NULL,
                is_value INTEGER NOT NULL
            );
            """
        )
    store_candidates(candidate_frame(candidate(kickoff=PAST)), ctx)
    columns = set(_read_table(ctx, "value_candidates").columns)
    assert {"result", "payout", "profit", "settled_at"} <= columns
    assert settle_from_scores([score()], ctx) == 1


def test_report_includes_realised_yield_and_credits(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            candidate(event_id="s1", selection="Anderlecht", price=4.0, kickoff=PAST),
            candidate(event_id="s2", selection="Westerlo", price=3.0, kickoff=PAST),
        ),
        ctx,
    )
    store_capture(ctx, "settle", "soccer_belgium_first_div", "scores", 2, 490)
    settle_from_scores(
        [
            score(event_id="s1", home_score=2, away_score=1),
            score(event_id="s2", home_score=0, away_score=2),
        ],
        ctx,
    )
    payload = report(ctx)
    realised = payload["realised"]
    assert realised["n"] == 2
    assert realised["won"] == 2
    assert realised["lost"] == 0
    assert realised["push"] == 0
    assert realised["yield"] == pytest.approx(((4.0 - 1.0) + (3.0 - 1.0)) / 2)
    assert realised["profit_ci"]["n"] == 2
    assert realised["profit_ci"]["mean"] == pytest.approx(realised["yield"])
    assert realised["profit_ci"]["ci"] is not None
    assert realised["by_competition"]["First Division A"]["n"] == 2
    assert payload["credits"]["remaining"] == 490


PAST_KICKOFF = "2026-10-29T19:45:00Z"


def _store_two_captures(ctx) -> None:
    for stamp in (
        datetime(2026, 10, 29, 10, tzinfo=timezone.utc),
        datetime(2026, 10, 29, 12, tzinfo=timezone.utc),
    ):
        store_candidates(
            build_candidates(
                unibet_frame(kickoff=PAST_KICKOFF),
                quote_frame(commence=PAST_KICKOFF),
                captured_at=stamp,
            ),
            ctx,
        )


def test_repeated_captures_count_as_one_bet(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    _store_two_captures(ctx)
    payload = report(ctx)
    assert payload["candidates"] == 6
    assert payload["value"] == 1


def test_settlement_settles_every_capture_but_counts_one_bet(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    _store_two_captures(ctx)
    scores = [
        {
            "event_id": "s1",
            "completed": True,
            "home": "Anderlecht",
            "away": "Westerlo",
            "home_score": 0,
            "away_score": 2,
        }
    ]
    assert settle_from_scores(scores, ctx) == 1
    assert pending_settlement(ctx).empty
    assert settle_from_scores(scores, ctx) == 0
    payload = report(ctx)
    assert payload["realised"]["n"] == 1
    assert payload["realised"]["won"] == 1


def test_last_run_reads_one_capture_kind(tmp_path) -> None:
    from paperlab.valuebet import last_run

    ctx = SimpleNamespace(root=tmp_path)
    assert last_run(ctx, "settle") is None
    store_capture(ctx, "settle", ["soccer_epl"], "scores", 2, 100)
    stamp = last_run(ctx, "settle")
    assert stamp is not None and stamp.tzinfo is not None
    assert last_run(ctx, "close") is None


CLOSE_STAMP = datetime(2026, 10, 31, 19, 0, tzinfo=timezone.utc)
SHARP_CLOSE = {"Anderlecht": 1.55, "Draw": 3.90, "Westerlo": 6.50}
BOOK_CLOSE = {"Anderlecht": 1.80, "Draw": 4.40, "Westerlo": 7.00}


def book_close_frame(
    prices: tuple[float, float, float] = (1.80, 4.40, 7.00),
    captured_at: datetime = CLOSE_STAMP,
) -> pd.DataFrame:
    return quote_frame(prices=prices, captured_at=captured_at).assign(
        bookmaker=UNIBET_BOOK
    )


def kambi_outcome(label: str, odds: int, kind: str) -> dict:
    return {
        "label": label,
        "englishLabel": label,
        "odds": odds,
        "status": "OPEN",
        "type": kind,
    }


def _upcoming(hours: int = 6) -> str:
    """A kick-off in the future, so the scan's in-play filter keeps the fixture."""
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def kambi_payload(
    event_id: int = 1001,
    home: str = "Anderlecht",
    away: str = "Westerlo",
    start: str | None = None,
) -> dict:
    start = start or _upcoming()
    event = {
        "id": event_id,
        "englishName": f"{home} - {away}",
        "homeName": home,
        "awayName": away,
        "start": start,
        "group": "First Division A",
        "path": [
            {"name": "Football", "englishName": "Football"},
            {"name": "Belgium", "englishName": "Belgium"},
            {"name": "First Division A", "englishName": "First Division A"},
        ],
    }
    offers = [
        {
            "betOfferType": {"englishName": "Match"},
            "criterion": {"englishLabel": "Full Time"},
            "outcomes": [
                kambi_outcome("1", 1630, "OT_ONE"),
                kambi_outcome("X", 4100, "OT_CROSS"),
                kambi_outcome("2", 6000, "OT_TWO"),
            ],
        },
        {
            "betOfferType": {"englishName": "Over/Under"},
            "criterion": {"englishLabel": "Total Goals"},
            "outcomes": [
                kambi_outcome("Over", 2010, "OT_OVER"),
                kambi_outcome("Under", 1850, "OT_UNDER"),
            ],
        },
    ]
    return {"events": [{"event": event, "betOffers": offers}]}


def odds_payload(markets: str = "h2h") -> list[dict]:
    offered = {part.strip() for part in str(markets).split(",") if part.strip()}
    rows: list[dict] = []
    if "h2h" in offered:
        rows.append(
            {
                "key": "h2h",
                "outcomes": [
                    {"name": "Anderlecht", "price": 1.70},
                    {"name": "Draw", "price": 3.80},
                    {"name": "Westerlo", "price": 5.20},
                ],
            }
        )
    if "totals" in offered:
        rows.append(
            {
                "key": "totals",
                "outcomes": [
                    {"name": "Over", "price": 1.95, "point": 2.5},
                    {"name": "Under", "price": 1.90, "point": 2.5},
                ],
            }
        )
    return [
        {
            "id": "s1",
            "sport_key": "soccer_belgium_first_div",
            "commence_time": _upcoming(),
            "home_team": "Anderlecht",
            "away_team": "Westerlo",
            "bookmakers": [{"key": "pinnacle", "markets": rows}],
        }
    ]


def offline_quotes(monkeypatch, handler) -> list[httpx.Request]:
    """Run the real quote fetch against a ``MockTransport``; return requests."""
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    real = sharp_module.fetch_market_quotes

    def wrapped(sport_keys=None, markets="h2h", **kwargs):
        with httpx.Client(
            base_url=sharp_module.BASE_URL,
            transport=httpx.MockTransport(record),
        ) as client:
            return real(sport_keys, markets=markets, client=client)

    monkeypatch.setenv(sharp_module.API_KEY_ENV, "offline-test-key")
    monkeypatch.setattr(sharp_module, "fetch_market_quotes", wrapped)
    return requests


def offline_offers(monkeypatch, payload: dict) -> list[httpx.Request]:
    """Run the real Kambi fetch against a ``MockTransport``; return requests."""
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    real = unibet_scan_module.fetch_offers

    def wrapped(sport, **kwargs):
        with httpx.Client(
            base_url=UNIBET_BASE_URL,
            transport=httpx.MockTransport(record),
        ) as client:
            return real(sport, client=client)

    monkeypatch.setattr(unibet_scan_module, "fetch_offers", wrapped)
    return requests


def test_store_closes_keeps_both_books_for_one_selection(tmp_path) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    sharp_frame = quote_frame(prices=(1.55, 3.90, 6.50), captured_at=CLOSE_STAMP)
    book_frame = book_close_frame()
    assert store_closes(sharp_frame, ctx) == 3
    assert store_closes(book_frame, ctx, source=UNIBET_BOOK) == 3
    assert store_closes(book_frame, ctx, source=UNIBET_BOOK) == 0
    stored = _read_table(ctx, "closes")
    assert len(stored) == 6
    assert set(stored["source"]) == {"pinnacle", UNIBET_BOOK}
    by_source = (
        stored[stored["selection"] == "Anderlecht"]
        .set_index("source")["price"]
        .to_dict()
    )
    assert by_source == {"pinnacle": 1.55, UNIBET_BOOK: 1.80}


def test_unibet_closes_match_kambi_roles_to_the_sharp_selection() -> None:
    targets = candidate_frame(
        candidate(event_id="s1", selection="Anderlecht", kickoff=at(60)),
        candidate(event_id="s1", selection="Draw", kickoff=at(60)),
        candidate(event_id="s1", selection="Westerlo", kickoff=at(60)),
    )
    targets["sport_key"] = "soccer_belgium_first_div"
    frame = unibet_closes(unibet_frame(event_id="u1", kickoff=at(60)), targets)
    assert list(frame["bookmaker"]) == [UNIBET_BOOK] * 3
    assert set(frame["event_id"]) == {"s1"}
    assert frame.set_index("selection")["price"].to_dict() == {
        "Anderlecht": pytest.approx(1.63),
        "Draw": pytest.approx(4.10),
        "Westerlo": pytest.approx(6.00),
    }
    other = candidate_frame(
        candidate(
            event_id="s9",
            home="Ajax",
            away="PSV",
            selection="Ajax",
            kickoff=at(60),
        )
    )
    other["sport_key"] = "soccer_belgium_first_div"
    assert unibet_closes(unibet_frame(event_id="u1", kickoff=at(60)), other).empty


def test_report_measures_clv_at_the_book_we_bet_at(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    ctx = SimpleNamespace(root=tmp_path)
    candidates = build_candidates(unibet_frame(), quote_frame(), captured_at=CAPTURED)
    store_candidates(candidates, ctx)
    store_quotes(quote_frame(captured_at=CAPTURED), ctx)
    store_closes(
        quote_frame(prices=(1.55, 3.90, 6.50), captured_at=CLOSE_STAMP), ctx
    )
    store_closes(book_close_frame(), ctx, source=UNIBET_BOOK)

    payload = report(ctx)
    value = candidates[candidates["is_value"]]
    expected_clv = (
        value["unibet_price"] / value["selection"].map(BOOK_CLOSE) - 1.0
    ).mean()
    expected_sharp = (
        value["unibet_price"] / value["selection"].map(SHARP_CLOSE) - 1.0
    ).mean()
    assert payload["clv_price"]["n"] == len(value)
    assert payload["clv_price"]["mean"] == pytest.approx(expected_clv)
    assert payload["edge_vs_sharp"]["n"] == len(value)
    assert payload["edge_vs_sharp"]["mean"] == pytest.approx(expected_sharp)
    assert payload["clv_price"]["mean"] != pytest.approx(expected_sharp)


def test_a_bet_with_only_a_sharp_close_has_no_price_clv(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        build_candidates(unibet_frame(), quote_frame(), captured_at=CAPTURED), ctx
    )
    store_quotes(quote_frame(captured_at=CAPTURED), ctx)
    store_closes(
        quote_frame(prices=(1.55, 3.90, 6.50), captured_at=CLOSE_STAMP), ctx
    )

    payload = report(ctx)
    assert payload["clv_price"] == {"n": 0, "events": 0, "mean": None, "ci": None}
    assert payload["edge_vs_sharp"]["n"] >= 1
    assert unibet_closing_price(ctx, before=KICKOFF).empty
    assert not closing_price(ctx, before=KICKOFF).empty


def scan_args() -> argparse.Namespace:
    return argparse.Namespace(
        sport="football",
        markets="h2h",
        sport_keys="soccer_belgium_first_div",
        min_hours=0.0,
        json=False,
    )


def scan_context(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        root=tmp_path,
        config=SimpleNamespace(
            data=SimpleNamespace(
                odds_sport_keys=["soccer_belgium_first_div"],
                valuebet_cushion=0.01,
            )
        ),
    )


def test_scan_writes_a_free_margin_observation(tmp_path, monkeypatch) -> None:
    ctx = scan_context(tmp_path)
    offline_offers(monkeypatch, kambi_payload())
    offline_quotes(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=odds_payload("h2h"),
            headers={"x-requests-remaining": "499"},
        ),
    )
    assert cmd_valuebet_scan(ctx, scan_args()) == 0

    margins = _read_table(ctx, "margins")
    assert list(margins["competition"]) == ["First Division A"]
    assert int(margins.loc[0, "events"]) == 1
    assert margins.loc[0, "overround"] == pytest.approx(
        1 / 1.63 + 1 / 4.10 + 1 / 6.00
    )


def test_scan_applies_the_measured_margin(tmp_path, monkeypatch) -> None:
    ctx = scan_context(tmp_path)
    monkeypatch.setattr(
        valuebet_module,
        "measured_margins",
        lambda ctx, min_events=50: {"First Division A": 0.005},
    )
    offline_offers(monkeypatch, kambi_payload())
    offline_quotes(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=odds_payload("h2h"),
            headers={"x-requests-remaining": "499"},
        ),
    )
    assert cmd_valuebet_scan(ctx, scan_args()) == 0

    stored = _read_table(ctx, "value_candidates")
    assert len(stored) == 3
    assert set(stored["margin"]) == {0.005}
    assert set(stored["threshold"]) == {0.015}


def test_scan_sport_keys_override_config_and_record_credits(
    tmp_path, monkeypatch
) -> None:
    ctx = SimpleNamespace(
        root=tmp_path,
        config=SimpleNamespace(
            data=SimpleNamespace(
                odds_sport_keys=["soccer_epl", "soccer_laliga"],
                valuebet_cushion=0.01,
            )
        ),
    )
    offline_offers(monkeypatch, kambi_payload())
    requests = offline_quotes(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=odds_payload(request.url.params["markets"]),
            headers={"x-requests-remaining": "498"},
        ),
    )
    args = argparse.Namespace(
        sport="football",
        markets="h2h,totals",
        sport_keys="soccer_belgium_first_div",
        min_hours=0.0,
        json=False,
    )
    assert cmd_valuebet_scan(ctx, args) == 0
    assert [request.url.path for request in requests] == [
        "/v4/sports/soccer_belgium_first_div/odds"
    ]
    assert requests[0].url.params["markets"] == "h2h,totals"
    captures = _read_table(ctx, "captures")
    assert list(captures["kind"]) == ["scan"]
    assert captures.loc[0, "sport_keys"] == "soccer_belgium_first_div"
    assert captures.loc[0, "markets"] == "h2h,totals"
    assert int(captures.loc[0, "credits_spent"]) == 2
    assert int(captures.loc[0, "credits_remaining"]) == 498


@pytest.mark.parametrize(
    "markets,expected",
    [
        ((("h2h", "Anderlecht"),), "h2h"),
        ((("totals 2.5", "Over"),), "totals"),
        ((("h2h", "Anderlecht"), ("totals 2.5", "Over")), "h2h,totals"),
    ],
)
def test_close_pass_requests_only_the_markets_in_the_window(
    tmp_path, monkeypatch, markets, expected
) -> None:
    monkeypatch.setattr(valuebet_module, "_now", lambda: NOW)
    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        candidate_frame(
            *[
                candidate(
                    event_id="s1", market=market, selection=selection, kickoff=at(60)
                )
                for market, selection in markets
            ]
        ),
        ctx,
    )
    store_quotes(
        quote_frame(event_id="s1", commence=at(60), sport_key="soccer_belgium_first_div"),
        ctx,
    )
    offline_offers(monkeypatch, kambi_payload(start=at(60)))
    requests = offline_quotes(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=odds_payload(request.url.params["markets"]),
            headers={"x-requests-remaining": "490"},
        ),
    )
    args = argparse.Namespace(
        min_minutes=30, max_minutes=70, markets=None, json=False
    )
    assert cmd_valuebet_close(ctx, args) == 0
    assert [request.url.params["markets"] for request in requests] == [expected]
    captures = _read_table(ctx, "captures")
    assert captures.loc[0, "kind"] == "close"
    assert captures.loc[0, "markets"] == expected
    assert int(captures.loc[0, "credits_spent"]) == len(expected.split(","))
    stored = _read_table(ctx, "closes")
    assert set(stored["source"]) == {"pinnacle", UNIBET_BOOK}


def test_active_competitions_only_counts_the_given_day() -> None:
    from paperlab.valuebet import active_competitions

    today = datetime.now(timezone.utc)
    frame = pd.concat(
        [
            unibet_frame(event_id="a", event_name="A FC - B FC", competition="League A",
                         kickoff=today.strftime("%Y-%m-%dT%H:%M:%SZ")),
            unibet_frame(event_id="b", event_name="C FC - D FC", competition="League B",
                         kickoff=(today + pd.Timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")),
        ],
        ignore_index=True,
    )
    assert active_competitions(frame, today) == {"League A"}


def test_prune_quotes_drops_only_rows_past_the_cutoff(tmp_path) -> None:
    from paperlab.valuebet import _read_table, prune_quotes

    ctx = SimpleNamespace(root=tmp_path)
    store_quotes(
        quote_frame(captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc)), ctx
    )
    store_quotes(
        quote_frame(
            captured_at=datetime.now(timezone.utc), commence=_upcoming()
        ),
        ctx,
    )
    result = prune_quotes(ctx, days=30)
    assert result["deleted"] == 3
    assert len(_read_table(ctx, "value_quotes")) == 3
    assert prune_quotes(ctx, days=30)["deleted"] == 0


def test_store_candidates_persists_the_competition_map(tmp_path) -> None:
    from paperlab.valuebet import competition_sport_keys

    ctx = SimpleNamespace(root=tmp_path)
    store_candidates(
        build_candidates(unibet_frame(), quote_frame(), captured_at=CAPTURED), ctx
    )
    assert competition_sport_keys(ctx) == {
        "First Division A": "soccer_belgium_first_div"
    }
