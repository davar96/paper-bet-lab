"""Totals and Asian-handicap research built on the scoreline model.

The 1X2 harness showed the Poisson model carries no information beyond the
closing line. This module asks the same question where the book's margin is
thinner and the model's natural output is a score distribution: Over/Under 2.5
and Asian handicaps.

The decision test is deliberately the same shape as the 1X2 one:

* ``model_prob`` comes from the walk-forward scoreline matrix at the quoted line.
* ``close_prob`` is the book's closing two-way price, normalised so the two
  selections sum to one (the multiplicative margin assumption, which is exact
  for a two-way market regardless of the push probability).
* ``expROI = close_prob * entry_odds - 1`` is expected profit per unit and is
  invariant to pushes, because a push returns the stake.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from .config import AppContext
from .football_model import score_matrix
from .soccer import DIVISIONS, _season_codes

TWO_WAY_COLUMNS = [
    "match_id",
    "season",
    "division",
    "league",
    "date",
    "home_team",
    "away_team",
    "home_goals",
    "away_goals",
    "book",
    "phase",
    "market",
    "line",
    "selection",
    "price",
]

TOTALS_BOOKS = {
    "b365": ("B365>2.5", "B365<2.5", "B365C>2.5", "B365C<2.5"),
    "ps": ("P>2.5", "P<2.5", "PC>2.5", "PC<2.5"),
    "max": ("Max>2.5", "Max<2.5", "MaxC>2.5", "MaxC<2.5"),
    "avg": ("Avg>2.5", "Avg<2.5", "AvgC>2.5", "AvgC<2.5"),
    "bfe": ("BFE>2.5", "BFE<2.5", "BFEC>2.5", "BFEC<2.5"),
}

HANDICAP_BOOKS = {
    "b365": ("B365AHH", "B365AHA", "B365CAHH", "B365CAHA"),
    "ps": ("PAHH", "PAHA", "PCAHH", "PCAHA"),
    "max": ("MaxAHH", "MaxAHA", "MaxCAHH", "MaxCAHA"),
    "avg": ("AvgAHH", "AvgAHA", "AvgCAHH", "AvgCAHA"),
}

MARKETS = ("totals", "handicap")
TOTALS_LINE = 2.5

# Divisions added for sample size. The top five leagues come from
# ``config.data.soccer_leagues`` and use the same performance model; these are
# fetched separately so the live soccer model's universe is untouched.
MARKET_LEAGUES = {
    "eng_championship": "E1",
    "eng_league_one": "E2",
    "scotland_prem": "SC0",
    "bundesliga2": "D2",
    "serie_b": "I2",
    "segunda": "SP2",
    "ligue2": "F2",
    "eredivisie": "N1",
    "belgium": "B1",
    "portugal": "P1",
    "turkey": "T1",
    "greece": "G1",
}


def _research_leagues(ctx: AppContext) -> dict[str, str]:
    leagues = dict(MARKET_LEAGUES)
    for key in ctx.config.data.soccer_leagues:
        if key in DIVISIONS:
            leagues.setdefault(key, DIVISIONS[key])
    return leagues


def download_market_leagues(
    ctx: AppContext,
    force: bool = False,
    max_age_hours: float = 24.0,
) -> list[Path]:
    """Fetch the extra divisions into the same cache layout as the top five."""
    target = ctx.raw_dir / "football"
    target.mkdir(parents=True, exist_ok=True)
    base = ctx.config.data.football_data_base_url.rstrip("/")
    codes = _season_codes(ctx)
    written: list[Path] = []
    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        headers={"User-Agent": "paper-bet-lab/0.1"},
    ) as client:
        for league, division in _research_leagues(ctx).items():
            for code in codes:
                path = target / f"{league}_{code}.csv"
                if not force and path.exists() and path.stat().st_size > 0:
                    written.append(path)
                    continue
                try:
                    response = client.get(f"{base}/{code}/{division}.csv")
                except Exception as error:  # noqa: BLE001
                    print(f"skip market league {league} {code}: {error}")
                    continue
                if response.status_code != 200 or len(response.content) < 500:
                    continue
                path.write_bytes(response.content)
                written.append(path)
    return written


def load_market_frames(ctx: AppContext) -> dict[str, pd.DataFrame]:
    """Results frames in the shape ``walk_forward_rates`` expects.

    football-data has no xG for these divisions, so the xG columns are NaN and
    the model falls back to goals.
    """
    frames: dict[str, pd.DataFrame] = {}
    for league in _research_leagues(ctx):
        parts: list[pd.DataFrame] = []
        for path in sorted((ctx.raw_dir / "football").glob(f"{league}_*.csv")):
            try:
                raw = pd.read_csv(path, encoding="utf-8-sig")
            except Exception:  # noqa: BLE001
                continue
            if not {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(raw.columns):
                continue
            parts.append(
                pd.DataFrame(
                    {
                        "date": pd.to_datetime(
                            raw["Date"], dayfirst=True, errors="coerce", format="mixed"
                        ),
                        "home_team": raw["HomeTeam"].astype(str).str.strip(),
                        "away_team": raw["AwayTeam"].astype(str).str.strip(),
                        "home_goals": pd.to_numeric(raw["FTHG"], errors="coerce"),
                        "away_goals": pd.to_numeric(raw["FTAG"], errors="coerce"),
                        "home_xg": np.nan,
                        "away_xg": np.nan,
                    }
                )
            )
        if not parts:
            continue
        frame = pd.concat(parts, ignore_index=True)
        frame = frame.dropna(
            subset=["date", "home_goals", "away_goals"]
        ).reset_index(drop=True)
        if frame.empty:
            continue
        frame["league"] = league
        frame["division"] = _research_leagues(ctx)[league]
        frames[league] = frame
    return frames


def _season_label(code: str) -> str:
    start = int(code[:2])
    start += 2000 if start < 70 else 1900
    return f"{start}-{str(start + 1)[-2:]}"


def _two_way(raw: pd.DataFrame, left: str, right: str) -> pd.DataFrame:
    if left not in raw.columns or right not in raw.columns:
        return pd.DataFrame(columns=["left", "right"])
    first = pd.to_numeric(raw[left], errors="coerce")
    second = pd.to_numeric(raw[right], errors="coerce")
    return pd.DataFrame({"left": first, "right": second})


def load_two_way_quotes(ctx: AppContext) -> pd.DataFrame:
    """Load Over/Under 2.5 and Asian-handicap quotes from the cached CSVs."""
    frames: list[pd.DataFrame] = []
    for league, division in _research_leagues(ctx).items():
        for path in sorted((ctx.raw_dir / "football").glob(f"{league}_*.csv")):
            code = path.stem.split("_")[-1]
            if not code.isdigit():
                continue
            try:
                raw = pd.read_csv(path, encoding="utf-8-sig")
            except Exception:  # noqa: BLE001
                continue
            if not {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(
                raw.columns
            ):
                continue
            season = _season_label(code)
            dates = pd.to_datetime(
                raw["Date"], dayfirst=True, errors="coerce", format="mixed"
            )
            home_goals = pd.to_numeric(raw["FTHG"], errors="coerce")
            away_goals = pd.to_numeric(raw["FTAG"], errors="coerce")
            keep = dates.notna() & home_goals.notna() & away_goals.notna()
            if not keep.any():
                continue
            raw = raw[keep].reset_index(drop=True)
            dates = dates[keep].reset_index(drop=True)
            home_goals = home_goals[keep].reset_index(drop=True)
            away_goals = away_goals[keep].reset_index(drop=True)
            base = pd.DataFrame(
                {
                    "season": season,
                    "division": division,
                    "league": league,
                    "date": dates,
                    "home_team": raw["HomeTeam"].astype(str).str.strip(),
                    "away_team": raw["AwayTeam"].astype(str).str.strip(),
                    "home_goals": home_goals,
                    "away_goals": away_goals,
                }
            )
            base["match_id"] = (
                base["season"]
                + ":"
                + division
                + ":"
                + base["date"].dt.strftime("%Y-%m-%d")
                + ":"
                + base["home_team"]
                + ":"
                + base["away_team"]
            )
            base = base.reset_index(drop=True)

            blocks: list[pd.DataFrame] = []
            for book, columns in TOTALS_BOOKS.items():
                for phase, (left, right) in (
                    ("pre", (columns[0], columns[1])),
                    ("close", (columns[2], columns[3])),
                ):
                    prices = _two_way(raw, left, right)
                    if prices.empty:
                        continue
                    block = base.copy()
                    block["book"] = book
                    block["phase"] = phase
                    block["market"] = "totals"
                    block["line"] = TOTALS_LINE
                    over = prices["left"].to_numpy()
                    under = prices["right"].to_numpy()
                    for selection, price in (("over", over), ("under", under)):
                        part = block.copy()
                        part["selection"] = selection
                        part["price"] = price
                        blocks.append(part)

            pre_lines = (
                pd.to_numeric(raw["AHh"], errors="coerce")
                if "AHh" in raw.columns
                else pd.Series(np.nan, index=raw.index)
            )
            close_lines = (
                pd.to_numeric(raw["AHCh"], errors="coerce")
                if "AHCh" in raw.columns
                else pd.Series(np.nan, index=raw.index)
            )
            for book, columns in HANDICAP_BOOKS.items():
                for phase, (left, right, line) in (
                    ("pre", (columns[0], columns[1], pre_lines)),
                    ("close", (columns[2], columns[3], close_lines)),
                ):
                    prices = _two_way(raw, left, right)
                    if prices.empty:
                        continue
                    block = base.copy()
                    block["book"] = book
                    block["phase"] = phase
                    block["market"] = "handicap"
                    block["line"] = line.to_numpy()
                    home = prices["left"].to_numpy()
                    away = prices["right"].to_numpy()
                    for selection, price in (("home", home), ("away", away)):
                        part = block.copy()
                        part["selection"] = selection
                        part["price"] = price
                        blocks.append(part)

            if blocks:
                frames.append(pd.concat(blocks, ignore_index=True))

    if not frames:
        return pd.DataFrame(columns=TWO_WAY_COLUMNS)
    frame = pd.concat(frames, ignore_index=True)
    frame = frame[
        frame["price"].notna() & (frame["price"] > 1.0)
    ]
    return frame[TWO_WAY_COLUMNS].reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Model probabilities from the scoreline matrix
# --------------------------------------------------------------------------- #


def totals_probabilities(matrix: np.ndarray, line: float = TOTALS_LINE) -> dict[str, float]:
    goals = np.add.outer(np.arange(matrix.shape[0]), np.arange(matrix.shape[1]))
    over = float(matrix[goals > line].sum())
    under = float(matrix[goals < line].sum())
    push = float(matrix[goals == line].sum())
    total = over + under + push
    if total <= 0:
        return {"over": 0.0, "under": 0.0, "push": 0.0}
    return {"over": over / total, "under": under / total, "push": push / total}


def _is_quarter(line: float) -> bool:
    return abs(line * 4 - round(line * 4)) < 1e-9 and abs(line * 2 - round(line * 2)) > 1e-9


def _handicap_single(matrix: np.ndarray, line: float) -> dict[str, float]:
    goals = np.subtract.outer(np.arange(matrix.shape[0]), np.arange(matrix.shape[1]))
    adjusted = goals + float(line)
    home = float(matrix[adjusted > 0].sum())
    away = float(matrix[adjusted < 0].sum())
    push = float(matrix[adjusted == 0].sum())
    total = home + away + push
    if total <= 0:
        return {"home": 0.0, "away": 0.0, "push": 0.0}
    return {"home": home / total, "away": away / total, "push": push / total}


def handicap_probabilities(matrix: np.ndarray, line: float) -> dict[str, float]:
    """P(home covers ``line``), P(push), P(away covers).

    ``line`` follows football-data's convention: positive means the home side
    receives a head start, so the home margin is ``home - away + line``. Quarter
    lines split the stake across the two adjacent half/whole lines, so the
    returned probabilities are the average of the two legs.
    """
    if _is_quarter(float(line)):
        low = _handicap_single(matrix, float(line) - 0.25)
        high = _handicap_single(matrix, float(line) + 0.25)
        return {key: (low[key] + high[key]) / 2.0 for key in ("home", "away", "push")}
    return _handicap_single(matrix, float(line))


def _model_matrix(rates: pd.Series) -> np.ndarray:
    return score_matrix(
        float(rates["lam_home"]), float(rates["lam_away"]), float(rates["rho"])
    )


def _normalise_two_way(left: float, right: float) -> tuple[float, float] | None:
    if not (left > 1.0 and right > 1.0):
        return None
    first, second = 1.0 / left, 1.0 / right
    total = first + second
    if total <= 0:
        return None
    return first / total, second / total


# --------------------------------------------------------------------------- #
# Strategy evaluation
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class MarketSpec:
    name: str
    market: str
    price_book: str
    edge_threshold: float

    def __post_init__(self) -> None:
        if self.market not in MARKETS:
            raise ValueError(f"unknown market {self.market!r}")


BET_COLUMNS = [
    "match_id",
    "season",
    "league",
    "date",
    "market",
    "line",
    "selection",
    "entry_odds",
    "model_prob",
    "close_prob",
    "clv_prob",
    "won",
    "push",
    "profit",
    "book",
]


def _aligned_lines(two_way: pd.DataFrame) -> pd.DataFrame:
    """Keep handicap matches whose line did not move between pre and close."""
    if two_way.empty:
        return two_way
    totals = two_way[two_way["market"] == "totals"]
    handicap = two_way[two_way["market"] == "handicap"]
    if handicap.empty:
        return totals
    lines = (
        handicap.drop_duplicates(["match_id", "phase"])[["match_id", "phase", "line"]]
        .pivot(index="match_id", columns="phase", values="line")
        .dropna()
    )
    stable = lines[lines["pre"] == lines["close"]].index
    return pd.concat(
        [totals, handicap[handicap["match_id"].isin(set(stable))]],
        ignore_index=True,
    )


def _settle_leg(
    market: str, selection: str, line: float, home_goals: float, away_goals: float
) -> tuple[float, float]:
    """(win_fraction, push_fraction) for a single (non-quarter) line."""
    if market == "totals":
        total = home_goals + away_goals
        if total == line:
            return 0.0, 1.0
        won = total > line if selection == "over" else total < line
        return (1.0, 0.0) if won else (0.0, 0.0)
    adjusted = (home_goals - away_goals) + line
    if adjusted == 0:
        return 0.0, 1.0
    won = adjusted > 0 if selection == "home" else adjusted < 0
    return (1.0, 0.0) if won else (0.0, 0.0)


def _settle(
    market: str, selection: str, line: float, home_goals: float, away_goals: float
) -> tuple[float, float]:
    """Settlement as fractions of the stake, so quarter lines split cleanly."""
    if market == "handicap" and _is_quarter(float(line)):
        low = _settle_leg(market, selection, float(line) - 0.25, home_goals, away_goals)
        high = _settle_leg(market, selection, float(line) + 0.25, home_goals, away_goals)
        return (low[0] + high[0]) / 2.0, (low[1] + high[1]) / 2.0
    return _settle_leg(market, selection, float(line), home_goals, away_goals)


def _profit(odds: float, won: float, push: float) -> float:
    return won * (odds - 1.0) - (1.0 - won - push)


def run_market_strategy(
    two_way: pd.DataFrame,
    rates: pd.DataFrame,
    spec: MarketSpec,
) -> pd.DataFrame:
    """Bet the highest-edge selection per match when it clears the threshold."""
    if two_way.empty or rates.empty:
        return pd.DataFrame(columns=BET_COLUMNS)
    frame = _aligned_lines(two_way)
    frame = frame[frame["market"] == spec.market]
    if frame.empty:
        return pd.DataFrame(columns=BET_COLUMNS)

    pre = frame[frame["phase"] == "pre"]
    close = frame[frame["phase"] == "close"]
    close_ps = close[close["book"] == "ps"]
    if close_ps.empty:
        return pd.DataFrame(columns=BET_COLUMNS)

    lookups: dict[tuple[str, str, float], dict[str, float]] = {}
    for (match_id, _), group in close_ps.groupby(["match_id", "line"]):
        prices = dict(zip(group["selection"], group["price"]))
        fair = _normalise_two_way(prices.get("home", prices.get("over", 0.0)),
                                  prices.get("away", prices.get("under", 0.0)))
        if fair is None:
            continue
        first, second = (("home", "away") if spec.market == "handicap" else ("over", "under"))
        lookups[(match_id, first, float(group["line"].iloc[0]))] = {first: fair[0], second: fair[1]}

    keyed = rates.set_index("match_id")
    rows: list[dict[str, Any]] = []
    for (match_id, line), group in pre.groupby(["match_id", "line"]):
        if match_id not in keyed.index:
            continue
        fair = lookups.get((match_id, "home" if spec.market == "handicap" else "over", float(line)))
        if fair is None:
            continue
        rate_row = keyed.loc[match_id]
        if spec.price_book == "best":
            pool = group[~group["book"].isin({"max", "avg"})]
        else:
            pool = group[group["book"] == spec.price_book]
        if pool.empty:
            continue
        best = (
            pool.sort_values(["selection", "price"], ascending=[True, False])
            .drop_duplicates("selection")
            .set_index("selection")
        )
        matrix = _model_matrix(rate_row)
        if spec.market == "totals":
            probs = totals_probabilities(matrix, float(line))
        else:
            probs = handicap_probabilities(matrix, float(line))
        candidates: list[tuple[float, str, float, str]] = []
        for selection in ("home", "away") if spec.market == "handicap" else ("over", "under"):
            if selection not in best.index:
                continue
            price = float(best.loc[selection, "price"])
            if not (1.0 < price < 100.0):
                continue
            edge = probs[selection] - 1.0 / price
            candidates.append((edge, selection, price, str(best.loc[selection, "book"])))
        if not candidates:
            continue
        edge, selection, price, book = max(candidates)
        if edge <= spec.edge_threshold:
            continue
        won, push = _settle(
            spec.market,
            selection,
            float(line),
            float(group["home_goals"].iloc[0]),
            float(group["away_goals"].iloc[0]),
        )
        profit = _profit(price, won, push)
        close_prob = fair[selection]
        entry_prob = 1.0 / price
        rows.append(
            {
                "match_id": match_id,
                "season": str(rate_row["season"]),
                "league": str(rate_row["league"]),
                "date": group["date"].iloc[0],
                "market": spec.market,
                "line": float(line),
                "selection": selection,
                "entry_odds": price,
                "model_prob": probs[selection],
                "close_prob": close_prob,
                "clv_prob": close_prob - entry_prob,
                "won": won,
                "push": push,
                "profit": profit,
                "book": book,
            }
        )
    return pd.DataFrame(rows, columns=BET_COLUMNS)


def summarize_bets(bets: pd.DataFrame) -> dict[str, Any]:
    if bets.empty:
        return {"n": 0, "events": 0, "roi": 0.0, "roi_ci": None, "clv": None, "clv_ci": None, "hit_rate": 0.0, "push_rate": 0.0}
    per_event = bets.groupby("match_id")["profit"].mean()
    events = len(per_event)
    has_clv = "clv_prob" in bets.columns
    clv = float(bets["clv_prob"].mean()) if has_clv else None
    per_event_clv = bets.groupby("match_id")["clv_prob"].mean() if has_clv else None
    return {
        "n": int(len(bets)),
        "events": int(events),
        "roi": float(bets["profit"].mean()),
        "roi_ci": _interval(per_event),
        "clv": clv,
        "clv_ci": _interval(per_event_clv) if per_event_clv is not None else None,
        "hit_rate": float(bets["won"].mean()),
        "push_rate": float(bets["push"].mean()) if "push" in bets.columns else 0.0,
    }


def _interval(values: pd.Series) -> tuple[float, float] | None:
    if len(values) < 2:
        return None
    mean = float(values.mean())
    sem = float(values.std(ddof=1) / math.sqrt(len(values)))
    if not math.isfinite(sem) or sem == 0:
        return mean, mean
    from scipy import stats

    low, high = stats.t.interval(0.95, len(values) - 1, loc=mean, scale=sem)
    return float(low), float(high)


def selection_table(
    two_way: pd.DataFrame,
    rates: pd.DataFrame,
    market: str,
) -> pd.DataFrame:
    """Every modelled selection at the closing line, for the information test."""
    column = "close_prob"
    frame = two_way[(two_way["market"] == market) & (two_way["phase"] == "close")]
    frame = frame[frame["book"] == "ps"]
    if frame.empty or rates.empty:
        return pd.DataFrame()
    keyed = rates.set_index("match_id")
    rows: list[dict[str, Any]] = []
    for (match_id, line), group in frame.groupby(["match_id", "line"]):
        if match_id not in keyed.index:
            continue
        prices = dict(zip(group["selection"], group["price"]))
        first, second = ("home", "away") if market == "handicap" else ("over", "under")
        fair = _normalise_two_way(prices.get(first, 0.0), prices.get(second, 0.0))
        if fair is None:
            continue
        matrix = _model_matrix(keyed.loc[match_id])
        probs = handicap_probabilities(matrix, float(line)) if market == "handicap" else totals_probabilities(matrix, float(line))
        home_goals = float(group["home_goals"].iloc[0])
        away_goals = float(group["away_goals"].iloc[0])
        for position, selection in enumerate((first, second)):
            won, push = _settle(market, selection, float(line), home_goals, away_goals)
            rows.append(
                {
                    "match_id": match_id,
                    "selection": selection,
                    column: fair[position],
                    "model_prob": probs[selection],
                    "won": float(won),
                    "won_conditional": (
                        float(won) / (1.0 - float(push)) if push < 1.0 else float("nan")
                    ),
                    "push": float(push),
                }
            )
    return pd.DataFrame(rows)


def conditional_information(table: pd.DataFrame) -> dict[str, Any]:
    """Does the model add information given the closing price?

    Fits ``won ~ logit(close_prob) + logit(model_prob)`` on both selections of
    every match. A coefficient on the model at or below zero means no
    information beyond the price.
    """
    from sklearn.linear_model import LogisticRegression

    if "won_conditional" in table.columns:
        frame = table[table["push"] < 1.0].dropna(subset=["won_conditional"])
        target = frame["won_conditional"].to_numpy()
    else:
        frame = table[table["push"] == 0].dropna()
        target = frame["won"].to_numpy()
    if len(frame) < 50:
        return {"n": int(len(frame)), "model_coefficient": None, "market_coefficient": None}
    features = np.column_stack(
        [_logit(frame["close_prob"].to_numpy()), _logit(frame["model_prob"].to_numpy())]
    )
    model = _fit_fractional(features, target)
    return {
        "n": int(len(frame)),
        "market_coefficient": float(model.coef_[0][0]),
        "model_coefficient": float(model.coef_[0][1]),
    }


def market_margins(two_way: pd.DataFrame) -> pd.DataFrame:
    """Mean overround per market, book and phase, in percent."""
    rows: list[dict[str, Any]] = []
    frame = two_way[two_way["book"].isin({"ps", "b365", "max", "avg"})]
    for (market, book, phase), group in frame.groupby(["market", "book", "phase"]):
        pivot = group.pivot_table(
            index=["match_id", "line"], columns="selection", values="price", aggfunc="first"
        )
        pairs = ("home", "away") if market == "handicap" else ("over", "under")
        if not set(pairs).issubset(pivot.columns):
            continue
        valid = pivot[list(pairs)].dropna()
        if valid.empty:
            continue
        margin = (1.0 / valid).sum(axis=1) - 1.0
        rows.append(
            {
                "market": market,
                "book": book,
                "phase": phase,
                "events": int(len(valid)),
                "margin": float(margin.mean()),
            }
        )
    return pd.DataFrame(rows).sort_values(["market", "phase", "margin"])


# --------------------------------------------------------------------------- #
# Calibrated walk-forward blend
# --------------------------------------------------------------------------- #

TABLE_COLUMNS = [
    "match_id",
    "season",
    "league",
    "date",
    "market",
    "line",
    "selection",
    "entry_odds",
    "entry_book",
    "market_pre_prob",
    "model_prob",
    "won",
    "won_conditional",
    "push",
]


def strategy_table(
    two_way: pd.DataFrame,
    rates: pd.DataFrame,
    market: str,
    price_book: str = "best",
    require_stable: bool = False,
) -> pd.DataFrame:
    """One row per modelled selection at the entry price, with the pre-match prior.

    Moving lines are included by default: the market prior and the model are
    both evaluated at the *entry* line, so the bet is internally consistent and
    the only thing lost is a closing-line comparison. ``require_stable`` keeps
    only matches whose line did not move.
    """
    if two_way.empty or rates.empty:
        return pd.DataFrame(columns=TABLE_COLUMNS)
    frame = _aligned_lines(two_way) if require_stable else two_way
    frame = frame[(frame["market"] == market) & (frame["phase"] == "pre")]
    if frame.empty:
        return pd.DataFrame(columns=TABLE_COLUMNS)
    keyed = rates.set_index("match_id")
    first, second = ("home", "away") if market == "handicap" else ("over", "under")
    rows: list[dict[str, Any]] = []
    for (match_id, line), group in frame.groupby(["match_id", "line"]):
        if match_id not in keyed.index:
            continue
        sharp = group[group["book"] == "ps"]
        if sharp.empty:
            continue
        sharp_prices = dict(zip(sharp["selection"], sharp["price"]))
        fair = _normalise_two_way(
            sharp_prices.get(first, 0.0), sharp_prices.get(second, 0.0)
        )
        if fair is None:
            continue
        pool = (
            group[~group["book"].isin({"max", "avg"})]
            if price_book == "best"
            else group[group["book"] == price_book]
        )
        if pool.empty:
            continue
        chosen = (
            pool.sort_values("price", ascending=False)
            .drop_duplicates("selection")
            .set_index("selection")
        )
        matrix = _model_matrix(keyed.loc[match_id])
        probs = (
            handicap_probabilities(matrix, float(line))
            if market == "handicap"
            else totals_probabilities(matrix, float(line))
        )
        home_goals = float(group["home_goals"].iloc[0])
        away_goals = float(group["away_goals"].iloc[0])
        for position, selection in enumerate((first, second)):
            if selection not in chosen.index:
                continue
            won, push = _settle(
                market, selection, float(line), home_goals, away_goals
            )
            rows.append(
                {
                    "match_id": match_id,
                    "season": str(keyed.loc[match_id, "season"]),
                    "league": str(keyed.loc[match_id, "league"]),
                    "date": group["date"].iloc[0],
                    "market": market,
                    "line": float(line),
                    "selection": selection,
                    "entry_odds": float(chosen.loc[selection, "price"]),
                    "entry_book": str(chosen.loc[selection, "book"]),
                    "market_pre_prob": fair[position],
                    "model_prob": probs[selection],
                    "won": float(won),
                    "won_conditional": (
                        float(won) / (1.0 - float(push)) if push < 1.0 else float("nan")
                    ),
                    "push": float(push),
                }
            )
    return pd.DataFrame(rows, columns=TABLE_COLUMNS)


def _logit(values: np.ndarray) -> np.ndarray:
    clipped = np.clip(values, 1e-6, 1 - 1e-6)
    return np.log(clipped / (1.0 - clipped))


def _fit_fractional(X: np.ndarray, y: np.ndarray, c: float = 1.0) -> LogisticRegression:
    """Logistic fit for fractional outcomes (quarter-line half-wins).

    A Bernoulli log-likelihood with fractional ``y`` equals the weighted sum of
    a win row (weight ``y``) and a loss row (weight ``1-y``), so the data is
    expanded rather than rounded.
    """
    outcomes = np.asarray(y, dtype=float)
    X2 = np.vstack([X, X])
    y2 = np.concatenate([np.ones(len(outcomes)), np.zeros(len(outcomes))])
    weights = np.concatenate([outcomes, 1.0 - outcomes])
    keep = weights > 0
    return LogisticRegression(C=c, max_iter=2000).fit(
        X2[keep], y2[keep], sample_weight=weights[keep]
    )


def calibrated_strategy(
    table: pd.DataFrame,
    *,
    threshold: float = 0.0,
    min_train: int = 500,
    c: float = 1.0,
) -> pd.DataFrame:
    """Walk-forward logistic blend of the market prior and the model.

    For each season the blend is fitted on earlier seasons only, so the
    prediction for a season never sees its own outcomes. This is the test that
    asks whether the model's *ranking* adds anything to the price, which the
    raw probability comparison cannot answer when the model is miscalibrated.
    """
    columns = list(TABLE_COLUMNS) + ["blend_prob", "edge", "profit"]
    if table.empty:
        return pd.DataFrame(columns=columns)
    seasons = sorted(table["season"].astype(str).unique())
    parts: list[pd.DataFrame] = []
    for season in seasons[1:]:
        train = table[table["season"].astype(str) < season]
        test = table[table["season"].astype(str) == season]
        if len(train) < min_train or test.empty:
            continue
        features = np.column_stack(
            [_logit(train["market_pre_prob"].to_numpy()), _logit(train["model_prob"].to_numpy())]
        )
        target = (
            train["won_conditional"]
            if "won_conditional" in train.columns
            else train["won"]
        )
        usable = np.isfinite(target.to_numpy(dtype=float))
        model = _fit_fractional(
            features[usable], target.to_numpy()[usable], c=c
        )
        test_features = np.column_stack(
            [_logit(test["market_pre_prob"].to_numpy()), _logit(test["model_prob"].to_numpy())]
        )
        probabilities = model.predict_proba(test_features)[:, 1]
        block = test.copy()
        block["blend_prob"] = probabilities
        block["edge"] = block["blend_prob"] - 1.0 / block["entry_odds"]
        block = block[(block["edge"] > threshold) & (block["push"] < 1.0)]
        if block.empty:
            continue
        block["profit"] = (
            block["won"] * (block["entry_odds"] - 1.0)
            - (1.0 - block["won"] - block["push"])
        )
        if "won_conditional" not in block.columns:
            block["won_conditional"] = block["won"]
        parts.append(block)
    if not parts:
        return pd.DataFrame(columns=columns)
    return pd.concat(parts, ignore_index=True)[columns]

