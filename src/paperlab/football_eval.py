"""Backtest harness for football prices from the long quote frame.

Three layers:

* :func:`fair_probabilities` turns one book's 1X2 prices into de-vigged
  probabilities per match, using the canonical de-vig methods in
  :mod:`paperlab.football_schema`.
* :class:`StrategySpec` plus :func:`run_strategy` simulate one selection rule
  against a sharp pre-match reference and settle every bet against the result
  and the sharp closing price.
* :func:`summarize` and :func:`walk_forward` report hit rate, ROI and closing
  line value with intervals clustered at the match level, because two bets on
  the same match are not independent observations.

Stake is one unit per bet, so ``profit`` is the decimal-odds return net of the
stake. All prices are decimal odds.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from .football_schema import OUTCOMES, devig, outcome_index

# Market aggregates describe a basket of books rather than a book you can bet
# with, so ``price_book='best'`` ignores them: taking their maximum would credit
# a price no single bookmaker offered.
AGGREGATE_BOOKS = frozenset({"max", "avg", "max_bb", "avg_bb"})

SELECTIONS = ("value", "longshot", "favourite", "draw")

BET_COLUMNS = [
    "match_id",
    "season",
    "league",
    "date",
    "selection",
    "entry_odds",
    "entry_prob",
    "sharp_pre_prob",
    "sharp_close_prob",
    "clv_prob",
    "won",
    "profit",
    "book",
    "strategy",
    "edge",
]

PRICE_EDGES = [1.0, 1.5, 2.0, 3.0, 5.0, 10.0, math.inf]
PRICE_LABELS = [
    "1.00-1.50",
    "1.50-2.00",
    "2.00-3.00",
    "3.00-5.00",
    "5.00-10.00",
    "10.00+",
]

_REQUIRED_QUOTE_COLUMNS = {
    "match_id",
    "book",
    "phase",
    "odds_home",
    "odds_draw",
    "odds_away",
}
_ODDS_COLUMNS = [f"odds_{outcome}" for outcome in OUTCOMES]


def _normalise_quotes(quotes: pd.DataFrame) -> pd.DataFrame:
    """Copy the quote frame with usable numeric prices only.

    A quote is usable when all three prices are finite and above 1.0; anything
    else (a missing book in that season, a suspended market) is dropped rather
    than imputed.
    """
    if not isinstance(quotes, pd.DataFrame):
        raise TypeError("quotes must be a pandas DataFrame")
    frame = quotes.copy()
    if "match_id" not in frame.columns and frame.index.name == "match_id":
        frame = frame.reset_index()
    missing = _REQUIRED_QUOTE_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"quotes missing columns: {sorted(missing)}")
    frame["match_id"] = frame["match_id"].astype(str)
    frame["book"] = frame["book"].astype(str)
    frame["phase"] = frame["phase"].astype(str)
    for column in _ODDS_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    values = frame[_ODDS_COLUMNS].to_numpy(dtype=float)
    usable = np.isfinite(values).all(axis=1) & (values > 1.0).all(axis=1)
    return frame[usable].reset_index(drop=True)


def fair_probabilities(
    quotes: pd.DataFrame,
    book: str = "ps",
    phase: str = "close",
    method: str = "power",
) -> pd.DataFrame:
    """De-vigged 1X2 probabilities for one book and phase.

    Returns one row per match, indexed by ``match_id``, with columns
    ``p_home``, ``p_draw``, ``p_away``. Matches without a usable quote for that
    book and phase are absent rather than zero-filled.
    """
    frame = _normalise_quotes(quotes)
    frame = frame[(frame["book"] == book) & (frame["phase"] == phase)]
    rows: dict[str, tuple[float, ...]] = {}
    for row in frame.itertuples(index=False):
        values = devig((row.odds_home, row.odds_draw, row.odds_away), method)
        if values is None:
            continue
        rows[row.match_id] = values
    index = pd.Index(sorted(rows), name="match_id")
    data = [rows[match_id] for match_id in index]
    return pd.DataFrame(
        data, index=index, columns=[f"p_{outcome}" for outcome in OUTCOMES], dtype=float
    )


@dataclass(frozen=True)
class StrategySpec:
    """One rule under test.

    ``price_book`` is a book code or ``'best'`` for the best pre-match price
    across the individual books. ``selection`` picks the outcome within a match;
    ``edge_threshold`` then decides whether that pick is bet at all (strictly
    greater). ``min_price``/``max_price`` bound the entry price, inclusive.
    """

    name: str
    price_book: str
    edge_threshold: float
    min_price: float = 1.0
    max_price: float = math.inf
    selection: str = "value"
    max_per_match: int = 1
    devig_method: str = "power"

    def __post_init__(self) -> None:
        if self.selection not in SELECTIONS:
            raise ValueError(
                f"unknown selection {self.selection!r}; expected one of {SELECTIONS}"
            )
        if self.max_per_match < 1:
            raise ValueError("max_per_match must be at least 1")
        if self.min_price < 1.0 or self.max_price < self.min_price:
            raise ValueError("price band must satisfy 1.0 <= min_price <= max_price")


@dataclass(frozen=True)
class _Candidate:
    index: int
    outcome: str
    price: float
    edge: float
    book: str


def _entry_prices(
    frame: pd.DataFrame, price_book: str
) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """Wide pre-match entry prices and their books, index ``match_id``.

    Columns are ``entry_home/draw/away`` and ``book_home/draw/away``. For
    ``'best'`` the maximum price wins, ties going to the alphabetically first
    book so the returned book is deterministic.
    """
    pre = frame[frame["phase"] == "pre"]
    if pre.empty:
        return None
    if price_book == "best":
        pool = pre[~pre["book"].isin(AGGREGATE_BOOKS)]
    else:
        pool = pre[pre["book"] == price_book]
    if pool.empty:
        return None
    long = pool.melt(
        id_vars=["match_id", "book"],
        value_vars=_ODDS_COLUMNS,
        var_name="outcome",
        value_name="price",
    )
    long["outcome"] = long["outcome"].str.removeprefix("odds_")
    long = long.sort_values(
        ["match_id", "outcome", "price", "book"],
        ascending=[True, True, False, True],
        kind="mergesort",
    )
    best = long.drop_duplicates(["match_id", "outcome"])
    prices = (
        best.pivot(index="match_id", columns="outcome", values="price")
        .reindex(columns=list(OUTCOMES))
        .rename(columns={outcome: f"entry_{outcome}" for outcome in OUTCOMES})
    )
    books = (
        best.pivot(index="match_id", columns="outcome", values="book")
        .reindex(columns=list(OUTCOMES))
        .rename(columns={outcome: f"book_{outcome}" for outcome in OUTCOMES})
    )
    return prices, books


def _match_outcomes(matches: pd.DataFrame | None, quotes: pd.DataFrame) -> pd.DataFrame:
    """``match_id, outcome`` from the results frame, else from the quotes."""
    source: pd.DataFrame
    if matches is None:
        source = quotes
    else:
        source = matches.copy()
        if "match_id" not in source.columns and source.index.name == "match_id":
            source = source.reset_index()
        if "match_id" not in source.columns:
            raise ValueError("matches must carry a match_id column or index")
        if not {"home_goals", "away_goals"}.issubset(source.columns):
            source = quotes
    if not {"home_goals", "away_goals"}.issubset(source.columns):
        raise ValueError("matches must carry home_goals and away_goals")
    results = source[["match_id", "home_goals", "away_goals"]].copy()
    results["match_id"] = results["match_id"].astype(str)
    results["home_goals"] = pd.to_numeric(results["home_goals"], errors="coerce")
    results["away_goals"] = pd.to_numeric(results["away_goals"], errors="coerce")
    results = results.drop_duplicates("match_id")
    outcomes: list[str | None] = []
    for home_goals, away_goals in zip(results["home_goals"], results["away_goals"]):
        index = outcome_index(home_goals, away_goals)
        outcomes.append(OUTCOMES[index] if index is not None else None)
    results["outcome"] = outcomes
    return results.dropna(subset=["outcome"])[["match_id", "outcome"]]


def _ordered_candidates(
    candidates: list[_Candidate], selection: str
) -> list[_Candidate]:
    if selection == "value":
        return sorted(candidates, key=lambda item: (-item.edge, item.price))
    if selection == "longshot":
        return sorted(candidates, key=lambda item: (-item.price, item.outcome))
    if selection == "favourite":
        return sorted(candidates, key=lambda item: (item.price, item.outcome))
    return [item for item in candidates if item.outcome == "draw"]


def run_strategy(
    quotes: pd.DataFrame,
    matches: pd.DataFrame | None,
    spec: StrategySpec,
) -> pd.DataFrame:
    """Simulate ``spec`` over every match that has the needed quotes.

    The sharp reference is book ``ps``, phase ``pre``, de-vigged with the
    default power method, and ``ps`` ``close`` for the closing value. Per
    outcome ``edge = sharp_pre_prob - 1/entry_odds``. Outcomes outside the price
    band cannot be bet and are removed before the rule picks; the rule then
    picks its top ``max_per_match`` outcomes and drops those whose edge does not
    clear the threshold. A match therefore produces between zero and
    ``max_per_match`` bets.

    ``matches`` supplies the result (``match_id`` plus ``home_goals`` and
    ``away_goals``); season, league and date come from the quote frame. Matches
    without a result are skipped, since ``won`` cannot be settled. The returned
    frame has :data:`BET_COLUMNS`; ``edge`` carries the pre-match edge used for
    the decision.
    """
    frame = _normalise_quotes(quotes)
    pre_ref = fair_probabilities(
        frame, "ps", "pre", method=spec.devig_method
    ).rename(columns={f"p_{outcome}": f"pre_{outcome}" for outcome in OUTCOMES})
    close_ref = fair_probabilities(
        frame, "ps", "close", method=spec.devig_method
    ).rename(columns={f"p_{outcome}": f"close_{outcome}" for outcome in OUTCOMES})
    entry = _entry_prices(frame, spec.price_book)
    if pre_ref.empty or close_ref.empty or entry is None:
        return pd.DataFrame(columns=BET_COLUMNS)

    prices, books = entry
    unique_rows = frame.drop_duplicates("match_id")
    available = [
        column for column in ("season", "league", "date") if column in frame.columns
    ]
    unique = unique_rows[["match_id", *available]].copy()
    for column in ("season", "league", "date"):
        if column not in unique.columns:
            unique[column] = None
    merged = (
        unique.merge(_match_outcomes(matches, frame), on="match_id", how="inner")
        .merge(pre_ref.reset_index(), on="match_id", how="inner")
        .merge(close_ref.reset_index(), on="match_id", how="inner")
        .merge(
            pd.concat([prices, books], axis=1).reset_index(),
            on="match_id",
            how="inner",
        )
    )
    if merged.empty:
        return pd.DataFrame(columns=BET_COLUMNS)

    rows: list[dict[str, Any]] = []
    for row in merged.itertuples(index=False):
        sharp_pre = (row.pre_home, row.pre_draw, row.pre_away)
        sharp_close = (row.close_home, row.close_draw, row.close_away)
        if not all(math.isfinite(value) for value in sharp_pre + sharp_close):
            continue
        prices_row = (row.entry_home, row.entry_draw, row.entry_away)
        books_row = (row.book_home, row.book_draw, row.book_away)
        candidates: list[_Candidate] = []
        for index, outcome in enumerate(OUTCOMES):
            price = prices_row[index]
            if not math.isfinite(price) or price <= 1.0:
                continue
            if not (spec.min_price <= price <= spec.max_price):
                continue
            candidates.append(
                _Candidate(
                    index=index,
                    outcome=outcome,
                    price=float(price),
                    edge=sharp_pre[index] - 1.0 / float(price),
                    book=str(books_row[index]),
                )
            )
        chosen = _ordered_candidates(candidates, spec.selection)[: spec.max_per_match]
        for candidate in chosen:
            if candidate.edge <= spec.edge_threshold:
                continue
            entry_prob = 1.0 / candidate.price
            won = candidate.outcome == row.outcome
            rows.append(
                {
                    "match_id": row.match_id,
                    "season": row.season,
                    "league": row.league,
                    "date": row.date,
                    "selection": candidate.outcome,
                    "entry_odds": candidate.price,
                    "entry_prob": entry_prob,
                    "sharp_pre_prob": sharp_pre[candidate.index],
                    "sharp_close_prob": sharp_close[candidate.index],
                    "clv_prob": sharp_close[candidate.index] - entry_prob,
                    "won": won,
                    "profit": candidate.price - 1.0 if won else -1.0,
                    "book": candidate.book,
                    "strategy": spec.name,
                    "edge": candidate.edge,
                }
            )
    bets = pd.DataFrame(rows, columns=BET_COLUMNS)
    if bets.empty:
        return bets
    bets["date"] = pd.to_datetime(bets["date"], errors="coerce")
    for column in (
        "entry_odds",
        "entry_prob",
        "sharp_pre_prob",
        "sharp_close_prob",
        "clv_prob",
        "profit",
        "edge",
    ):
        bets[column] = bets[column].astype(float)
    bets["won"] = bets["won"].astype(bool)
    return (
        bets.sort_values(["date", "match_id"], kind="mergesort")
        .reset_index(drop=True)
    )


def attach_book_close(bets: pd.DataFrame, quotes: pd.DataFrame) -> pd.DataFrame:
    """Add the entry book's own closing price for the bet's selection.

    A strategy that looks profitable against a sharp *closing* line but not
    against the *same book's* closing price is measuring a snapshot mismatch
    between two books, not a price improvement the bettor could capture. Use
    this column as the robustness check on any positive result.
    """
    columns = list(bets.columns) + ["book_close_odds"]
    if bets.empty:
        return pd.DataFrame(columns=columns)
    close = quotes[quotes["phase"] == "close"].copy()
    if close.empty:
        return bets.assign(book_close_odds=pd.Series(dtype=float))
    long = close.melt(
        id_vars=["match_id", "book"],
        value_vars=["odds_home", "odds_draw", "odds_away"],
        var_name="outcome",
        value_name="book_close_odds",
    )
    long["outcome"] = long["outcome"].str.removeprefix("odds_")
    merged = bets.merge(
        long,
        left_on=["match_id", "book", "selection"],
        right_on=["match_id", "book", "outcome"],
        how="left",
    )
    return merged.drop(columns=["outcome"])


def expected_roi(bets: pd.DataFrame, column: str = "sharp_close_prob") -> float | None:
    """Mean ROI implied by a probability column, or None on an empty frame."""
    if bets.empty or column not in bets.columns:
        return None
    values = pd.to_numeric(bets[column], errors="coerce")
    odds = pd.to_numeric(bets["entry_odds"], errors="coerce")
    ratio = (values * odds - 1.0).dropna()
    return float(ratio.mean()) if len(ratio) else None


def expected_roi_own_close(
    bets: pd.DataFrame, quotes: pd.DataFrame, method: str = "power"
) -> float | None:
    """Expected ROI against the entry book's own de-vigged closing line.

    This is the like-for-like counterpart of :func:`expected_roi`. A strategy
    that is positive against Pinnacle's close but flat here is exploiting a
    snapshot mismatch between two books rather than a capturable price.
    """
    if bets.empty:
        return None
    ratios: list[pd.Series] = []
    for book, group in bets.groupby("book"):
        fair = fair_probabilities(quotes, str(book), "close", method=method)
        if fair.empty:
            continue
        long = fair.reset_index().melt(
            id_vars="match_id", var_name="outcome", value_name="p_close"
        )
        long["outcome"] = long["outcome"].str.removeprefix("p_")
        merged = group.merge(
            long,
            left_on=["match_id", "selection"],
            right_on=["match_id", "outcome"],
            how="left",
        )
        odds = pd.to_numeric(merged["entry_odds"], errors="coerce")
        prob = pd.to_numeric(merged["p_close"], errors="coerce")
        ratios.append((prob * odds - 1.0).dropna())
    if not ratios:
        return None
    combined = pd.concat(ratios)
    return float(combined.mean()) if len(combined) else None


def _cluster_interval(frame: pd.DataFrame, column: str) -> tuple[float, float] | None:
    """95% t-interval on per-match means, i.e. one observation per match.

    Collapsing to the match first keeps a match with two correlated bets from
    counting as two independent draws.
    """
    means = frame.groupby("match_id", sort=False)[column].mean().astype(float)
    count = len(means)
    if count < 2:
        return None
    mean = float(means.mean())
    half = float(
        stats.t.ppf(0.975, count - 1) * means.std(ddof=1) / math.sqrt(count)
    )
    return mean - half, mean + half


def _group_summary(frame: pd.DataFrame, column: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for label, group in frame.groupby(column, sort=True):
        groups[str(label)] = {
            "n": int(len(group)),
            "events": int(group["match_id"].nunique()),
            "hit_rate": float(group["won"].mean()),
            "roi": float(group["profit"].mean()),
            "clv_mean": float(group["clv_prob"].mean()),
            "clv_median": float(group["clv_prob"].median()),
        }
    return groups


def _empty_summary() -> dict[str, Any]:
    return {
        "n": 0,
        "events": 0,
        "hit_rate": 0.0,
        "hit_rate_ci": None,
        "roi": 0.0,
        "roi_ci": None,
        "clv_mean": 0.0,
        "clv_mean_ci": None,
        "clv_median": 0.0,
        "by_season": {},
        "by_league": {},
        "by_price_bucket": {},
    }


def summarize(bets: pd.DataFrame) -> dict[str, Any]:
    """Aggregate a bet frame, with intervals clustered by match.

    ``roi`` is mean profit per unit stake. ``hit_rate``, ``roi`` and
    ``clv_mean`` carry 95% t-intervals over per-match means; ``clv_median`` is a
    point estimate because a clustered median has no closed form here.
    """
    required = {
        "match_id",
        "won",
        "profit",
        "clv_prob",
        "season",
        "league",
        "entry_odds",
    }
    missing = required - set(bets.columns)
    if missing:
        raise ValueError(f"bets missing columns: {sorted(missing)}")
    if bets.empty:
        return _empty_summary()
    frame = bets.copy()
    frame["won"] = frame["won"].astype(bool)
    numeric = ["profit", "clv_prob", "entry_odds"]
    for column in numeric:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if not np.isfinite(frame[numeric].to_numpy(dtype=float)).all():
        raise ValueError(f"bets contain non-finite {', '.join(numeric)}")
    buckets = pd.cut(
        frame["entry_odds"], bins=PRICE_EDGES, labels=PRICE_LABELS, right=False
    )
    frame["price_bucket"] = buckets.astype(object)
    return {
        "n": int(len(frame)),
        "events": int(frame["match_id"].nunique()),
        "hit_rate": float(frame["won"].mean()),
        "hit_rate_ci": _cluster_interval(frame, "won"),
        "roi": float(frame["profit"].mean()),
        "roi_ci": _cluster_interval(frame, "profit"),
        "clv_mean": float(frame["clv_prob"].mean()),
        "clv_mean_ci": _cluster_interval(frame, "clv_prob"),
        "clv_median": float(frame["clv_prob"].median()),
        "by_season": _group_summary(frame, "season"),
        "by_league": _group_summary(frame, "league"),
        "by_price_bucket": _group_summary(frame, "price_bucket"),
    }


def walk_forward(bets: pd.DataFrame) -> list[dict[str, Any]]:
    """One season summary per season, in order, with the running P&L attached.

    Each entry is :func:`summarize` for that season plus ``season``, ``cum_n``,
    ``cum_profit`` and ``cum_roi``, so reading ``cum_profit`` down the list is
    the cumulative unit-stake P&L series.
    """
    if bets.empty:
        return []
    frame = bets.copy()
    frame["season"] = frame["season"].fillna("unknown").astype(str)
    seasons = sorted(
        season for season in frame["season"].unique() if season != "unknown"
    )
    if (frame["season"] == "unknown").any():
        seasons.append("unknown")
    summaries: list[dict[str, Any]] = []
    cumulative_n = 0
    cumulative_profit = 0.0
    for season in seasons:
        group = frame[frame["season"] == season]
        entry = summarize(group)
        entry["season"] = season
        cumulative_n += entry["n"]
        cumulative_profit += float(group["profit"].astype(float).sum())
        entry["cum_n"] = cumulative_n
        entry["cum_profit"] = cumulative_profit
        entry["cum_roi"] = cumulative_profit / cumulative_n if cumulative_n else 0.0
        summaries.append(entry)
    return summaries
