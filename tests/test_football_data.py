from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from paperlab.config import AppContext
from paperlab.football_data import (
    MATCH_COLUMNS,
    load_matches,
    load_quotes,
    summarize_quotes,
)
from paperlab.football_schema import QUOTE_COLUMNS
from paperlab.soccer import DIVISIONS

# Pre-2019 seasons publish BbMx*/BbAv* instead of Max*/Avg*, and only Pinnacle
# has a closing price; Date leads the header so the BOM is load-bearing.
OLD_COLUMNS = [
    "Date",
    "HomeTeam",
    "AwayTeam",
    "FTHG",
    "FTAG",
    "FTR",
    "PSH",
    "PSD",
    "PSA",
    "B365H",
    "B365D",
    "B365A",
    "BbMxH",
    "BbMxD",
    "BbMxA",
    "BbAvH",
    "BbAvD",
    "BbAvA",
    "PSCH",
    "PSCD",
    "PSCA",
]

OLD_ROWS = [
    {
        "Date": "08/08/2015",
        "HomeTeam": "Bournemouth",
        "AwayTeam": "Aston Villa",
        "FTHG": 0,
        "FTAG": 1,
        "FTR": "A",
        "PSH": 2.50,
        "PSD": 3.40,
        "PSA": 4.00,
        "B365H": 2.60,
        "B365D": 3.50,
        "B365A": 3.90,
        "BbMxH": 2.70,
        "BbMxD": 3.70,
        "BbMxA": 4.20,
        "BbAvH": 2.50,
        "BbAvD": 3.50,
        "BbAvA": 4.00,
        "PSCH": 2.55,
        "PSCD": 3.55,
        "PSCA": 4.10,
    },
    {
        "Date": "09/08/2015",
        "HomeTeam": "Chelsea",
        "AwayTeam": "Swansea",
        "FTHG": 2,
        "FTAG": 2,
        "FTR": "D",
        "PSH": 1.50,
        "PSD": 4.00,
        "PSA": 7.00,
        "B365H": 1.52,
        "B365D": 4.20,
        "B365A": 6.50,
        "BbMxH": 1.55,
        "BbMxD": 4.30,
        "BbMxA": 7.50,
        "BbAvH": 1.45,
        "BbAvD": 4.00,
        "BbAvA": 7.00,
        "PSCH": 1.48,
        "PSCD": 4.10,
        "PSCA": 6.80,
    },
]

MODERN_COLUMNS = [
    "Div",
    "Date",
    "Time",
    "HomeTeam",
    "AwayTeam",
    "FTHG",
    "FTAG",
    "FTR",
    "B365H",
    "B365D",
    "B365A",
    "MaxH",
    "MaxD",
    "MaxA",
    "AvgH",
    "AvgD",
    "AvgA",
    "BFEH",
    "BFED",
    "BFEA",
    "B365CH",
    "B365CD",
    "B365CA",
    "MaxCH",
    "MaxCD",
    "MaxCA",
    "AvgCH",
    "AvgCD",
    "AvgCA",
    "BFECH",
    "BFECD",
    "BFECA",
]

MODERN_ROWS = [
    {
        "Div": "E0",
        "Date": "15/08/2025",
        "Time": "20:00",
        "HomeTeam": "Liverpool",
        "AwayTeam": "Bournemouth",
        "FTHG": 4,
        "FTAG": 2,
        "FTR": "H",
        "B365H": 1.30,
        "B365D": 6.00,
        "B365A": 8.50,
        "MaxH": 1.34,
        "MaxD": 6.50,
        "MaxA": 9.50,
        "AvgH": 1.31,
        "AvgD": 5.96,
        "AvgA": 8.31,
        "BFEH": 1.33,
        "BFED": 6.10,
        "BFEA": 8.70,
        "B365CH": 1.29,
        "B365CD": 6.25,
        "B365CA": 9.00,
        "MaxCH": 1.30,
        "MaxCD": 6.00,
        "MaxCA": 9.50,
        "AvgCH": 1.30,
        "AvgCD": 5.75,
        "AvgCA": 8.00,
        "BFECH": 1.31,
        "BFECD": 5.75,
        "BFECA": 8.00,
    },
    {
        "Div": "E0",
        "Date": "16/08/2025",
        "Time": "15:00",
        "HomeTeam": "Arsenal",
        "AwayTeam": "Chelsea",
        "FTHG": 1,
        "FTAG": 0,
        "FTR": "H",
        "B365H": 1.80,
        "B365D": 3.60,
        "B365A": 4.20,
        "MaxH": 1.85,
        "MaxD": 3.70,
        "MaxA": 4.30,
        "AvgH": 1.80,
        "AvgD": 3.50,
        "AvgA": 4.10,
        "BFEH": 1.82,
        "BFED": 3.60,
        "BFEA": 4.20,
        "B365CH": 1.75,
        "B365CD": 3.60,
        "B365CA": 4.40,
        "MaxCH": 1.80,
        "MaxCD": 3.70,
        "MaxCA": 4.30,
        "AvgCH": 1.79,
        "AvgCD": 3.55,
        "AvgCA": 4.20,
        "BFECH": 1.78,
        "BFECD": 3.60,
        "BFECA": 4.25,
    },
    # 3-1 home win. Pre-match B365H == 1.0, MaxH == 0 and BFEH missing are all
    # unusable prices; only the average pre price survives.
    {
        "Div": "E0",
        "Date": "17/08/2025",
        "Time": "15:00",
        "HomeTeam": "Spurs",
        "AwayTeam": "Watford",
        "FTHG": 3,
        "FTAG": 1,
        "FTR": "H",
        "B365H": 1.00,
        "B365D": 3.50,
        "B365A": 4.00,
        "MaxH": 0.0,
        "MaxD": 3.50,
        "MaxA": 4.00,
        "AvgH": 3.10,
        "AvgD": 3.40,
        "AvgA": 2.40,
        "B365CH": 1.60,
        "B365CD": 3.80,
        "B365CA": 5.00,
        "MaxCH": 1.62,
        "MaxCD": 3.85,
        "MaxCA": 5.10,
        "AvgCH": 1.58,
        "AvgCD": 3.78,
        "AvgCA": 4.95,
        "BFECH": 1.61,
        "BFECD": 3.80,
        "BFECA": 5.00,
    },
    # Unparseable date: dropped from both the quote and match frames.
    {
        "Div": "E0",
        "Date": "not-a-date",
        "Time": "15:00",
        "HomeTeam": "Norwich",
        "AwayTeam": "Everton",
        "FTHG": 1,
        "FTAG": 1,
        "FTR": "D",
        "B365H": 2.10,
        "B365D": 3.40,
        "B365A": 3.60,
        "MaxH": 2.15,
        "MaxD": 3.45,
        "MaxA": 3.65,
        "AvgH": 2.10,
        "AvgD": 3.40,
        "AvgA": 3.60,
        "BFEH": 2.12,
        "BFED": 3.42,
        "BFEA": 3.62,
        "B365CH": 2.05,
        "B365CD": 3.45,
        "B365CA": 3.70,
        "MaxCH": 2.10,
        "MaxCD": 3.50,
        "MaxCA": 3.75,
        "AvgCH": 2.06,
        "AvgCD": 3.44,
        "AvgCA": 3.68,
        "BFECH": 2.08,
        "BFECD": 3.46,
        "BFECA": 3.70,
    },
]

BAD_MATCH_ID = "2025-26:E0:2025-08-17:Spurs:Watford"


def _write_season(
    ctx: AppContext,
    filename: str,
    columns: list[str],
    rows: list[dict[str, object]],
) -> Path:
    target = ctx.raw_dir / "football"
    target.mkdir(parents=True, exist_ok=True)
    path = target / filename
    frame = pd.DataFrame(rows, columns=columns)
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return path


@pytest.fixture()
def football_ctx(ctx: AppContext) -> AppContext:
    ctx.config.data.soccer_leagues = ["epl"]
    ctx.config.data.football_leagues = ["epl"]
    _write_season(ctx, "epl_1516.csv", OLD_COLUMNS, OLD_ROWS)
    _write_season(ctx, "epl_2526.csv", MODERN_COLUMNS, MODERN_ROWS)
    return ctx


def test_old_style_file_with_bom_header_is_parsed(football_ctx: AppContext) -> None:
    path = football_ctx.raw_dir / "football" / "epl_1516.csv"
    # Date is the first column, so a BOM left in place would hide the date
    # column and suppress every quote from this file.
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")

    quotes = load_quotes(football_ctx)
    old = quotes[quotes["season"] == "2015-16"]
    assert len(old) == 10
    assert set(old["book"]) == {"ps", "b365", "max", "avg"}


def test_load_quotes_matches_canonical_contract(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    assert list(quotes.columns) == QUOTE_COLUMNS
    assert len(quotes) == 31
    assert set(quotes["season"]) == {"2015-16", "2025-26"}
    assert set(quotes["league"]) == {"epl"}
    assert set(quotes["division"]) == {"E0"}
    assert set(quotes["phase"]) == {"pre", "close"}
    assert set(quotes["book"]) == {"ps", "b365", "max", "avg", "bfe"}
    assert quotes["date"].dtype == "datetime64[ns]"
    assert not quotes.duplicated(subset=["match_id", "book", "phase"]).any()
    odds = quotes[["odds_home", "odds_draw", "odds_away"]]
    assert (odds > 1.0).all().all()
    goals = quotes[["home_goals", "away_goals"]]
    assert goals["home_goals"].dtype == "float64"
    assert goals["away_goals"].dtype == "float64"


def test_match_id_and_season_from_filename(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    row = quotes[quotes["home_team"] == "Bournemouth"].iloc[0]
    assert row["match_id"] == "2015-16:E0:2015-08-08:Bournemouth:Aston Villa"
    assert row["date"] == pd.Timestamp("2015-08-08")


def test_old_season_uses_betbrain_aggregates(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    old = quotes[quotes["season"] == "2015-16"]
    max_rows = old[old["book"] == "max"]
    assert set(max_rows["phase"]) == {"pre"}
    assert sorted(max_rows["odds_home"]) == [1.55, 2.70]
    avg_rows = old[old["book"] == "avg"]
    assert set(avg_rows["phase"]) == {"pre"}
    assert sorted(avg_rows["odds_home"]) == [1.45, 2.50]
    close_books = set(old[old["phase"] == "close"]["book"])
    assert close_books == {"ps"}


def test_modern_season_emits_closing_aggregates(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    modern = quotes[quotes["season"] == "2025-26"]
    assert len(modern) == 21
    counts = modern.groupby(["phase", "book"]).size().to_dict()
    assert counts == {
        ("pre", "avg"): 3,
        ("pre", "b365"): 2,
        ("pre", "bfe"): 2,
        ("pre", "max"): 2,
        ("close", "avg"): 3,
        ("close", "b365"): 3,
        ("close", "bfe"): 3,
        ("close", "max"): 3,
    }


def test_max_book_appears_once_per_match_and_phase(
    football_ctx: AppContext,
) -> None:
    quotes = load_quotes(football_ctx)
    max_rows = quotes[quotes["book"] == "max"]
    assert len(max_rows) == 7
    assert not max_rows.duplicated(subset=["match_id", "phase"]).any()
    assert "max_bb" not in set(quotes["book"])
    assert "avg_bb" not in set(quotes["book"])


def test_bad_odds_rows_are_dropped(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    bad = quotes[quotes["match_id"] == BAD_MATCH_ID]
    assert set(zip(bad["book"], bad["phase"])) == {
        ("avg", "pre"),
        ("b365", "close"),
        ("max", "close"),
        ("avg", "close"),
        ("bfe", "close"),
    }
    pre_avg = bad[(bad["book"] == "avg") & (bad["phase"] == "pre")].iloc[0]
    assert (pre_avg["odds_home"], pre_avg["odds_draw"], pre_avg["odds_away"]) == (
        3.10,
        3.40,
        2.40,
    )


def test_unparseable_dates_are_dropped(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    matches = load_matches(football_ctx)
    assert "Norwich" not in set(quotes["home_team"])
    assert "Norwich" not in set(matches["home_team"])
    assert len(matches) == 5


def test_load_matches_outcomes(football_ctx: AppContext) -> None:
    matches = load_matches(football_ctx)
    assert list(matches.columns) == MATCH_COLUMNS
    assert len(matches) == 5
    assert not matches.duplicated(subset=["match_id"]).any()
    assert matches["outcome"].dtype.kind == "i"
    outcomes = {
        row.match_id: row.outcome for row in matches.itertuples(index=False)
    }
    assert outcomes == {
        "2015-16:E0:2015-08-08:Bournemouth:Aston Villa": 2,
        "2015-16:E0:2015-08-09:Chelsea:Swansea": 1,
        "2025-26:E0:2025-08-15:Liverpool:Bournemouth": 0,
        "2025-26:E0:2025-08-16:Arsenal:Chelsea": 0,
        BAD_MATCH_ID: 0,
    }
    assert matches["date"].dtype == "datetime64[ns]"
    assert set(matches["season"]) == {"2015-16", "2025-26"}


def test_summarize_quotes_counts(football_ctx: AppContext) -> None:
    quotes = load_quotes(football_ctx)
    summary = summarize_quotes(quotes)
    assert list(summary.columns) == ["season", "book", "phase", "quotes"]
    assert int(summary["quotes"].sum()) == len(quotes)
    season_totals = summary.groupby("season")["quotes"].sum().to_dict()
    assert season_totals == {"2015-16": 10, "2025-26": 21}
    row = summary[
        (summary["season"] == "2015-16")
        & (summary["book"] == "max")
        & (summary["phase"] == "pre")
    ]
    assert int(row["quotes"].iloc[0]) == 2
    modern_close = summary[
        (summary["season"] == "2025-26") & (summary["phase"] == "close")
    ]
    assert int(modern_close["quotes"].sum()) == 12


def test_empty_cache_returns_empty_frames(ctx: AppContext) -> None:
    ctx.config.data.soccer_leagues = ["epl"]
    ctx.config.data.football_leagues = ["epl"]
    quotes = load_quotes(ctx)
    matches = load_matches(ctx)
    summary = summarize_quotes(quotes)
    assert quotes.empty
    assert list(quotes.columns) == QUOTE_COLUMNS
    assert quotes["date"].dtype == "datetime64[ns]"
    assert matches.empty
    assert list(matches.columns) == MATCH_COLUMNS
    assert matches["date"].dtype == "datetime64[ns]"
    assert summary.empty
    assert list(summary.columns) == ["season", "book", "phase", "quotes"]


def test_league_without_division_mapping_is_skipped(
    football_ctx: AppContext,
) -> None:
    football_ctx.config.data.football_leagues = ["epl", "unknownleague"]
    _write_season(
        football_ctx, "unknownleague_1516.csv", OLD_COLUMNS, OLD_ROWS
    )
    quotes = load_quotes(football_ctx)
    assert set(quotes["league"]) == {"epl"}
    assert len(quotes) == 31


def test_newly_mapped_division_is_loaded(football_ctx: AppContext) -> None:
    football_ctx.config.data.football_leagues = ["epl", "eng_championship"]
    _write_season(
        football_ctx, "eng_championship_2526.csv", MODERN_COLUMNS, MODERN_ROWS
    )
    quotes = load_quotes(football_ctx)
    matches = load_matches(football_ctx)
    championship = quotes[quotes["league"] == "eng_championship"]
    assert len(championship) == 21
    # The file's Div column is not read; the code comes from the file key.
    assert set(championship["division"]) == {"E1"}
    assert set(championship["match_id"]) == {
        "2025-26:E1:2025-08-15:Liverpool:Bournemouth",
        "2025-26:E1:2025-08-16:Arsenal:Chelsea",
        BAD_MATCH_ID.replace("E0", "E1"),
    }
    assert set(matches[matches["league"] == "eng_championship"]["division"]) == {
        "E1"
    }
    assert len(matches[matches["league"] == "eng_championship"]) == 3
    assert len(quotes[quotes["league"] == "epl"]) == 31


def test_loader_reads_football_leagues_not_soccer_leagues(
    football_ctx: AppContext,
) -> None:
    _write_season(
        football_ctx, "eng_championship_2526.csv", MODERN_COLUMNS, MODERN_ROWS
    )
    football_ctx.config.data.soccer_leagues = ["epl", "eng_championship"]
    quotes = load_quotes(football_ctx)
    assert set(quotes["league"]) == {"epl"}


def test_football_leagues_covers_every_division(ctx: AppContext) -> None:
    data = ctx.config.data
    assert data.soccer_leagues == ["epl", "laliga", "bundesliga", "seriea", "ligue1"]
    assert len(data.football_leagues) == 17
    assert set(data.football_leagues) == set(DIVISIONS)
    assert DIVISIONS["eng_championship"] == "E1"
    assert DIVISIONS["scotland_prem"] == "SC0"
