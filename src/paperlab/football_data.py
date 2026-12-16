"""Load football-data.co.uk season CSVs as canonical long quote frames.

The cached files live in ``ctx.raw_dir / "football"`` and are named
``{league}_{seasoncode}.csv`` (for example ``epl_2324.csv``). Header layout
varies by season: the 2025-26 files start with a UTF-8 BOM, older seasons have
no ``Time`` column and publish only the Betbrain ``BbMx*``/``BbAv*`` aggregates
instead of the modern ``Max*``/``Avg*`` ones, and closing columns appear only
alongside a modern aggregate. Nothing here indexes columns by position; every
field is looked up by name and simply skipped when absent. Two cached 2018-19
files are not valid UTF-8 and are re-read as latin-1 rather than dropped.

``load_quotes`` returns the long quote frame documented in
``football_schema.py``: one row per match, book and phase. ``load_matches``
returns one row per match with the final result. Both share the same parsing
rules, so ``load_quotes(...).drop_duplicates("match_id")`` always agrees with
``load_matches``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterator

import numpy as np
import pandas as pd

from .config import AppContext
from .football_schema import (
    BOOK_PREFIXES,
    MARKET_PREFIXES,
    QUOTE_COLUMNS,
    outcome_index,
)
from .soccer import DIVISIONS

MATCH_COLUMNS = [
    "match_id",
    "season",
    "division",
    "league",
    "date",
    "home_team",
    "away_team",
    "home_goals",
    "away_goals",
    "outcome",
]

_BASE_COLUMNS = MATCH_COLUMNS[:9]
_RESULT_COLUMNS = ("Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG")
_FILE_RE = re.compile(r"^(?P<league>[a-z0-9_]+)_(?P<code>\d{4})$")
_FLOAT_COLUMNS = {
    "home_goals",
    "away_goals",
    "odds_home",
    "odds_draw",
    "odds_away",
}
_INT_COLUMNS = {"outcome"}

# Both aggregate families mean the same thing (best/average market price), so
# they collapse onto one book name. They never coexist in a single season file,
# but order them explicitly to keep exactly one row per match and phase if they
# ever do.
_MARKET_BOOKS = {
    "max": ("max", "max_bb"),
    "avg": ("avg", "avg_bb"),
}


def _season_label(code: str) -> str:
    """``2324`` -> ``2023-24``."""
    start = int(code[:2])
    start += 2000 if start < 70 else 1900
    return f"{start}-{str(start + 1)[-2:]}"


def _parse_dates(values: pd.Series) -> pd.Series:
    parsed = pd.to_datetime(
        values, dayfirst=True, errors="coerce", format="mixed"
    )
    return parsed.astype("datetime64[ns]")


def _empty_frame(columns: list[str]) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            column: pd.Series(
                dtype=(
                    "float64"
                    if column in _FLOAT_COLUMNS
                    else "int64"
                    if column in _INT_COLUMNS
                    else "object"
                )
            )
            for column in columns
        }
    )
    if "date" in frame.columns:
        frame["date"] = _parse_dates(frame["date"])
    return frame


def _read_csv(path: Path) -> pd.DataFrame | None:
    """Read a season file, retrying as latin-1 when it is not valid UTF-8.

    Two cached files (serie_b and scotland_prem 2018-19) carry a stray
    non-breaking space that breaks UTF-8 decoding; the affected cell is a
    match-stat count, so decoding them as latin-1 loses nothing.
    """
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, encoding=encoding)
        except UnicodeDecodeError:
            continue
        except Exception as error:  # noqa: BLE001 - one bad file should not stop the load
            print(f"skip football file {path.name}: {error}")
            return None
    print(f"skip football file {path.name}: undecodable")
    return None


def _read_season(
    path: Path,
    league: str,
    division: str,
    season: str,
) -> pd.DataFrame | None:
    frame = _read_csv(path)
    if frame is None:
        return None
    if not set(_RESULT_COLUMNS).issubset(frame.columns):
        return None
    frame = frame.copy()
    frame["date"] = _parse_dates(frame["Date"])
    frame["home_goals"] = pd.to_numeric(
        frame["FTHG"], errors="coerce"
    ).astype(float)
    frame["away_goals"] = pd.to_numeric(
        frame["FTAG"], errors="coerce"
    ).astype(float)
    frame = frame.dropna(
        subset=["date", "HomeTeam", "AwayTeam", "home_goals", "away_goals"]
    )
    frame["home_team"] = frame["HomeTeam"].astype(str).str.strip()
    frame["away_team"] = frame["AwayTeam"].astype(str).str.strip()
    frame = frame[
        frame["home_team"].ne("") & frame["away_team"].ne("")
    ].reset_index(drop=True)
    stamps = frame["date"].dt.strftime("%Y-%m-%d")
    frame["match_id"] = [
        f"{season}:{division}:{stamp}:{home}:{away}"
        for stamp, home, away in zip(stamps, frame["home_team"], frame["away_team"])
    ]
    frame["season"] = season
    frame["division"] = division
    frame["league"] = league
    return frame


def _season_frames(
    ctx: AppContext,
) -> Iterator[tuple[str, str, str, pd.DataFrame]]:
    raw_root = ctx.raw_dir / "football"
    for league in ctx.config.data.football_leagues:
        division = DIVISIONS.get(league)
        if not division:
            print(f"skip football league {league}: no division mapping")
            continue
        for path in sorted(raw_root.glob(f"{league}_*.csv")):
            match = _FILE_RE.match(path.stem)
            if match is None or match["league"] != league:
                continue
            season = _season_label(match["code"])
            frame = _read_season(path, league, division, season)
            if frame is None or frame.empty:
                continue
            yield league, division, season, frame


def _valid_prices(
    frame: pd.DataFrame, columns: tuple[str, ...]
) -> pd.DataFrame | None:
    if any(column not in frame.columns for column in columns):
        return None
    prices = frame.loc[:, list(columns)].apply(pd.to_numeric, errors="coerce")
    values = prices.to_numpy(dtype=float)
    keep = np.isfinite(values).all(axis=1) & (values > 1.0).all(axis=1)
    if not keep.any():
        return None
    return prices.loc[keep]


def _quote_block(
    frame: pd.DataFrame,
    book: str,
    phase: str,
    columns: tuple[str, ...],
) -> pd.DataFrame | None:
    prices = _valid_prices(frame, columns)
    if prices is None:
        return None
    block = frame.loc[prices.index, _BASE_COLUMNS].copy()
    block["book"] = book
    block["phase"] = phase
    block["odds_home"] = prices.iloc[:, 0].to_numpy(dtype=float)
    block["odds_draw"] = prices.iloc[:, 1].to_numpy(dtype=float)
    block["odds_away"] = prices.iloc[:, 2].to_numpy(dtype=float)
    return block[QUOTE_COLUMNS]


def _market_columns(
    frame: pd.DataFrame,
    families: tuple[str, ...],
    phase: str,
) -> tuple[str, ...] | None:
    span = slice(0, 3) if phase == "pre" else slice(3, 6)
    for name in families:
        columns = MARKET_PREFIXES[name][span]
        if all(
            column is not None and column in frame.columns for column in columns
        ):
            return columns
    return None


def _quotes_for(frame: pd.DataFrame) -> list[pd.DataFrame]:
    blocks: list[pd.DataFrame] = []
    for book, columns in BOOK_PREFIXES.items():
        for phase, span in (("pre", slice(0, 3)), ("close", slice(3, 6))):
            block = _quote_block(frame, book, phase, columns[span])
            if block is not None:
                blocks.append(block)
    for book, families in _MARKET_BOOKS.items():
        for phase in ("pre", "close"):
            columns = _market_columns(frame, families, phase)
            if columns is None:
                continue
            block = _quote_block(frame, book, phase, columns)
            if block is not None:
                blocks.append(block)
    return blocks


def load_quotes(ctx: AppContext) -> pd.DataFrame:
    """Return the canonical long quote frame for every cached season file.

    A quote is emitted only when all three prices are finite and greater than
    one. Matches without a parseable date or a final score are skipped, since
    the quote frame carries the result alongside the price.
    """
    blocks: list[pd.DataFrame] = []
    for _, _, _, frame in _season_frames(ctx):
        blocks.extend(_quotes_for(frame))
    if not blocks:
        return _empty_frame(QUOTE_COLUMNS)
    quotes = pd.concat(blocks, ignore_index=True)
    quotes = quotes.drop_duplicates(
        subset=["match_id", "book", "phase"], keep="first"
    )
    quotes = quotes.sort_values(
        ["date", "division", "match_id", "book", "phase"], kind="stable"
    )
    return quotes.reset_index(drop=True)[QUOTE_COLUMNS]


def load_matches(ctx: AppContext) -> pd.DataFrame:
    """One row per match with ``outcome`` coded 0=home, 1=draw, 2=away."""
    frames: list[pd.DataFrame] = []
    for _, _, _, frame in _season_frames(ctx):
        block = frame[_BASE_COLUMNS].copy()
        block["outcome"] = [
            outcome_index(home, away)
            for home, away in zip(block["home_goals"], block["away_goals"])
        ]
        frames.append(block)
    if not frames:
        return _empty_frame(MATCH_COLUMNS)
    matches = pd.concat(frames, ignore_index=True)
    matches = matches.dropna(subset=["outcome"])
    matches = matches.drop_duplicates(subset=["match_id"], keep="first")
    matches["outcome"] = matches["outcome"].astype(int)
    matches = matches.sort_values(
        ["date", "division", "match_id"], kind="stable"
    )
    return matches.reset_index(drop=True)[MATCH_COLUMNS]


def summarize_quotes(frame: pd.DataFrame) -> pd.DataFrame:
    """Quote counts by season, book and phase."""
    columns = ["season", "book", "phase", "quotes"]
    if frame.empty:
        empty = {
            column: pd.Series(dtype="int64" if column == "quotes" else "object")
            for column in columns
        }
        return pd.DataFrame(empty)
    summary = (
        frame.groupby(["season", "book", "phase"], dropna=False)
        .size()
        .rename("quotes")
        .reset_index()
        .sort_values(["season", "book", "phase"], kind="stable")
        .reset_index(drop=True)
    )
    summary["quotes"] = summary["quotes"].astype(int)
    return summary[columns]
