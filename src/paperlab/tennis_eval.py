"""Tennis edge research: does a serve/return model beat the Pinnacle close?

The guardrail is the same test that retired the football models: fit

    outcome ~ logit(p_close) + logit(p_model)

on out-of-sample matches and ask whether the model coefficient stays positive
once the sharp closing price is in the regression. The interval is clustered by
match, because a naive one would treat correlated observations as independent.

Layers:

* :func:`load_odds` reads the tennis-data.co.uk workbooks and resolves the
  abbreviated player names against the Sackmann canonicals.
* :func:`join_odds` pairs each Sackmann match with the tennis-data row for the
  same two players in the same tournament window.
* :func:`build_feature_rows` computes causal, decayed, opponent-adjusted hold
  and break rates plus rest and workload. Only matches strictly before the
  current date enter a feature.
* :func:`walk_forward` refits per season, so no match is predicted by a model
  that has seen it.
* :func:`evaluate` runs the guardrail, per tour, per surface and per favourite
  price band.

Only prices travel from the odds file. The match result is taken from Sackmann,
and the row orientation is alphabetical, so neither the odds nor the result can
leak into a feature.
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .config import AppContext
from .data import download_sackmann, load_matches
from .tennisdata import NameResolver, download_tennisdata

VERSION = "tennis-edge-v1.0"

FEATURES = [
    "hold_a",
    "break_a",
    "hold_b",
    "break_b",
    "rest_a",
    "rest_b",
    "matches_7d_a",
    "matches_7d_b",
    "matches_14d_a",
    "matches_14d_b",
    "surface_change_a",
    "surface_change_b",
    "best_of5",
]

HALF_LIFE_DAYS = 180.0
MIN_WEIGHT = 0.5
MAX_REST_DAYS = 30.0
JOIN_TOLERANCE_DAYS = 16
FIRST_SEASON = 2010
LAST_SEASON = 2026
MIN_TRAIN_ROWS = 500

SURFACE_HOLD = {"Hard": 0.80, "Clay": 0.75, "Grass": 0.83}
DEFAULT_HOLD = 0.80

PRICE_EDGES = [1.0, 1.30, 1.60, 2.20, math.inf]
PRICE_LABELS = ["1.00-1.30", "1.30-1.60", "1.60-2.20", "2.20+"]

_EPOCH = pd.Timestamp("2000-01-01")


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _day(date: pd.Timestamp) -> float:
    return float((date - _EPOCH).days)


def _hold(sv_gms: Any, bp_faced: Any, bp_saved: Any) -> float | None:
    """Games held from serve stats: (SvGms - (bpFaced - bpSaved)) / SvGms."""
    games = _num(sv_gms)
    faced = _num(bp_faced)
    saved = _num(bp_saved)
    if games is None or faced is None or saved is None or games <= 0:
        return None
    value = (games - (faced - saved)) / games
    return min(1.0, max(0.0, value))


def _logit(probability: np.ndarray, eps: float = 1e-6) -> np.ndarray:
    clipped = np.clip(np.asarray(probability, dtype=float), eps, 1.0 - eps)
    return np.log(clipped / (1.0 - clipped))


class _Decayed:
    """Exponentially decayed sums keyed by two strings, advanced lazily.

    Keys are ``(player, surface)`` for player rates and ``("", surface)`` for
    the tour surface baseline. Reads advance the key to the query day, which is
    safe because the corpus is walked in chronological order and therefore the
    query day never goes backwards.
    """

    def __init__(self, half_life_days: float) -> None:
        self.half_life = half_life_days
        self._state: dict[tuple[str, str], list[float]] = {}

    def _advance(self, key: tuple[str, str], day: float) -> list[float]:
        state = self._state.get(key)
        if state is None:
            state = [day, 0.0, 0.0, 0.0]
            self._state[key] = state
        elif day > state[0]:
            factor = 0.5 ** ((day - state[0]) / self.half_life)
            state[1] *= factor
            state[2] *= factor
            state[3] *= factor
            state[0] = day
        return state

    def add(
        self, key: tuple[str, str], day: float, hold: float, brk: float
    ) -> None:
        state = self._advance(key, day)
        state[1] += 1.0
        state[2] += hold
        state[3] += brk

    def mean(self, key: tuple[str, str], day: float) -> tuple[float, float, float]:
        """Decayed ``(hold, break, weight)``; zeros when the key is unseen."""
        if key not in self._state:
            return 0.0, 0.0, 0.0
        state = self._advance(key, day)
        if state[1] <= 0.0:
            return 0.0, 0.0, 0.0
        return state[2] / state[1], state[3] / state[1], state[1]


@dataclass
class _Player:
    last_date: pd.Timestamp | None = None
    last_surface: str | None = None
    recent: deque[pd.Timestamp] = field(default_factory=deque)


def _baseline(
    baselines: _Decayed, surface: str, day: float
) -> tuple[float, float]:
    default = SURFACE_HOLD.get(surface, DEFAULT_HOLD)
    hold, brk, weight = baselines.mean(("", surface), day)
    if weight < MIN_WEIGHT:
        return default, 1.0 - default
    return hold, brk


def _rates(
    stats: _Decayed,
    baselines: _Decayed,
    player: str,
    surface: str,
    day: float,
) -> tuple[float, float]:
    """Player's decayed surface rates, falling back to all-surface then baseline."""
    hold, brk, weight = stats.mean((player, surface), day)
    if weight < MIN_WEIGHT:
        hold, brk, weight = stats.mean((player, "*"), day)
    if weight < MIN_WEIGHT:
        return _baseline(baselines, surface, day)
    return hold, brk


def _rest_days(player: _Player, date: pd.Timestamp) -> float:
    if player.last_date is None:
        return MAX_REST_DAYS
    return float(min(MAX_REST_DAYS, max(0.0, (date - player.last_date).days)))


def _count_recent(player: _Player, date: pd.Timestamp, days: int) -> int:
    return sum(1 for previous in player.recent if (date - previous).days <= days)


def build_feature_rows(
    matches: pd.DataFrame, half_life_days: float = HALF_LIFE_DAYS
) -> pd.DataFrame:
    """One row per match with causal pre-match features.

    Row orientation is alphabetical (``player_a`` is the alphabetically first
    name), which is independent of the result, and ``target`` is 1 when
    ``player_a`` won. Matches are processed one date at a time: a feature for a
    match on date ``d`` can only use matches with a date strictly before ``d``,
    so same-day matches cannot leak into each other.
    """
    frame = matches.sort_values("date", kind="stable").reset_index(drop=True)
    stats = _Decayed(half_life_days)
    baselines = _Decayed(half_life_days)
    players: dict[str, _Player] = {}
    rows: list[dict[str, Any]] = []
    for date, group in frame.groupby("date", sort=True):
        day = _day(pd.Timestamp(date))
        updates: list[tuple[str, str, str, float | None, float | None]] = []
        for row in group.itertuples(index=False):
            winner = str(row.winner_name)
            loser = str(row.loser_name)
            if winner == loser:
                continue
            surface = str(row.surface)
            player_a, player_b = sorted((winner, loser))
            hold_winner = _hold(row.w_SvGms, row.w_bpFaced, row.w_bpSaved)
            hold_loser = _hold(row.l_SvGms, row.l_bpFaced, row.l_bpSaved)
            break_winner = None if hold_loser is None else 1.0 - hold_loser
            break_loser = None if hold_winner is None else 1.0 - hold_winner
            if player_a == winner:
                hold_a, break_a = hold_winner, break_winner
                hold_b, break_b = hold_loser, break_loser
            else:
                hold_a, break_a = hold_loser, break_loser
                hold_b, break_b = hold_winner, break_winner

            raw_hold_a, raw_break_a = _rates(
                stats, baselines, player_a, surface, day
            )
            raw_hold_b, raw_break_b = _rates(
                stats, baselines, player_b, surface, day
            )
            mean_hold, mean_break = _baseline(baselines, surface, day)
            # Opponent-adjusted rate = own decayed rate minus how far the
            # opponent's complementary skill sits from the tour average. A big
            # returner lowers your expected hold, a big server your break rate.
            adj_hold_a = raw_hold_a - (raw_break_b - mean_break)
            adj_break_a = raw_break_a - (raw_hold_b - mean_hold)
            adj_hold_b = raw_hold_b - (raw_break_a - mean_break)
            adj_break_b = raw_break_b - (raw_hold_a - mean_hold)

            player_a_state = players.setdefault(player_a, _Player())
            player_b_state = players.setdefault(player_b, _Player())
            best_of = _num(getattr(row, "best_of", None))
            rows.append(
                {
                    "match_key": getattr(row, "match_key", len(rows)),
                    "date": pd.Timestamp(date),
                    "year": int(pd.Timestamp(date).year),
                    "tour": str(getattr(row, "tour", "")),
                    "surface": surface,
                    "player_a": player_a,
                    "player_b": player_b,
                    "target": 1 if winner == player_a else 0,
                    "hold_a_raw": raw_hold_a,
                    "break_a_raw": raw_break_a,
                    "hold_b_raw": raw_hold_b,
                    "break_b_raw": raw_break_b,
                    "hold_a": adj_hold_a,
                    "break_a": adj_break_a,
                    "hold_b": adj_hold_b,
                    "break_b": adj_break_b,
                    "rest_a": _rest_days(player_a_state, pd.Timestamp(date)),
                    "rest_b": _rest_days(player_b_state, pd.Timestamp(date)),
                    "matches_7d_a": _count_recent(
                        player_a_state, pd.Timestamp(date), 7
                    ),
                    "matches_7d_b": _count_recent(
                        player_b_state, pd.Timestamp(date), 7
                    ),
                    "matches_14d_a": _count_recent(
                        player_a_state, pd.Timestamp(date), 14
                    ),
                    "matches_14d_b": _count_recent(
                        player_b_state, pd.Timestamp(date), 14
                    ),
                    "surface_change_a": int(
                        player_a_state.last_surface is not None
                        and player_a_state.last_surface != surface
                    ),
                    "surface_change_b": int(
                        player_b_state.last_surface is not None
                        and player_b_state.last_surface != surface
                    ),
                    "best_of5": int(best_of == 5) if best_of is not None else 0,
                    "series": str(getattr(row, "series", "") or ""),
                    "psw_a": getattr(row, "psw_a", np.nan),
                    "psl_a": getattr(row, "psl_a", np.nan),
                    "b365_a": getattr(row, "b365_a", np.nan),
                    "b365_b": getattr(row, "b365_b", np.nan),
                }
            )
            updates.append((winner, loser, surface, hold_winner, hold_loser))

        for winner, loser, surface, hold_winner, hold_loser in updates:
            if hold_winner is not None and hold_loser is not None:
                stats.add((winner, surface), day, hold_winner, 1.0 - hold_loser)
                stats.add((loser, surface), day, hold_loser, 1.0 - hold_winner)
                stats.add((winner, "*"), day, hold_winner, 1.0 - hold_loser)
                stats.add((loser, "*"), day, hold_loser, 1.0 - hold_winner)
                baselines.add(("", surface), day, hold_winner, 1.0 - hold_winner)
                baselines.add(("", surface), day, hold_loser, 1.0 - hold_loser)
            for name in (winner, loser):
                state = players.setdefault(name, _Player())
                state.last_date = pd.Timestamp(date)
                state.last_surface = surface
                state.recent.append(pd.Timestamp(date))
                cutoff = pd.Timestamp(date) - pd.Timedelta(days=14)
                while state.recent and state.recent[0] < cutoff:
                    state.recent.popleft()
    return pd.DataFrame(rows)


def load_odds(
    ctx: AppContext, canonical: dict[str, set[str]]
) -> pd.DataFrame:
    """tennis-data.co.uk rows with player names resolved to Sackmann canonicals.

    The workbooks publish ``PSW``/``PSL`` (Pinnacle) and ``B365W``/``B365L``
    (Bet365), always oriented winner/loser. Years only available as ``.xls``
    are skipped: reading them needs ``xlrd``, which the project does not ship.
    """
    resolvers = {
        tour: NameResolver(names) for tour, names in canonical.items() if names
    }
    frames: list[pd.DataFrame] = []
    for path in sorted((ctx.raw_dir / "tennisdata").glob("*.xlsx")):
        tour = path.name.split("_", 1)[0]
        resolver = resolvers.get(tour)
        if resolver is None:
            continue
        frame = pd.read_excel(path)
        if frame.empty:
            continue
        renamed = frame.rename(
            columns={
                "Date": "date",
                "Tournament": "tourney_name",
                "Surface": "surface",
                "Round": "round",
                "Best of": "best_of",
                "Winner": "winner_raw",
                "Loser": "loser_raw",
                "PSW": "psw",
                "PSL": "psl",
                "B365W": "b365w",
                "B365L": "b365l",
                "Comment": "comment",
            }
        )
        if not {"date", "winner_raw", "loser_raw", "surface"}.issubset(
            renamed.columns
        ):
            print(f"skip tennis-data {path.name}: missing columns")
            continue
        if "comment" in renamed.columns:
            renamed = renamed[renamed["comment"] == "Completed"]
        renamed = renamed.copy()
        renamed["surface"] = renamed["surface"].astype(str).str.strip()
        renamed = renamed[renamed["surface"].isin(["Hard", "Clay", "Grass"])]
        renamed["date"] = pd.to_datetime(renamed["date"], errors="coerce")
        renamed = renamed.dropna(subset=["date", "winner_raw", "loser_raw"])
        renamed["winner_name"] = renamed["winner_raw"].map(resolver.resolve)
        renamed["loser_name"] = renamed["loser_raw"].map(resolver.resolve)
        renamed = renamed.dropna(subset=["winner_name", "loser_name"])
        for column in ("psw", "psl", "b365w", "b365l"):
            if column in renamed.columns:
                renamed[column] = pd.to_numeric(renamed[column], errors="coerce")
            else:
                renamed[column] = np.nan
        renamed["tour"] = tour
        # ATP workbooks carry a ``Series`` column and WTA workbooks a ``Tier``
        # column for the same concept; keep whichever one is present.
        level = renamed["Series"] if "Series" in renamed.columns else renamed.get("Tier")
        renamed["series"] = "" if level is None else level.astype(str)
        frames.append(
            renamed[
                [
                    "date",
                    "tour",
                    "tourney_name",
                    "series",
                    "surface",
                    "best_of",
                    "winner_name",
                    "loser_name",
                    "psw",
                    "psl",
                    "b365w",
                    "b365l",
                ]
            ]
        )
        print(
            f"tennis-data odds {tour} {path.stem}: rows={len(renamed)}"
        )
    if not frames:
        return pd.DataFrame(
            columns=[
                "date",
                "tour",
                "tourney_name",
                "series",
                "surface",
                "best_of",
                "winner_name",
                "loser_name",
                "psw",
                "psl",
                "b365w",
                "b365l",
            ]
        )
    odds = pd.concat(frames, ignore_index=True)
    return odds.sort_values("date", kind="stable").reset_index(drop=True)


def _pair_key(tour: str, winner: str, loser: str) -> tuple[str, str, str]:
    first, second = sorted((winner, loser))
    return str(tour), first, second


def join_odds(
    matches: pd.DataFrame, odds: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Attach oriented Pinnacle and Bet365 prices to each Sackmann match.

    Sackmann's ``tourney_date`` is the event's first day, while tennis-data
    carries the actual match date, so the join is on the player pair plus the
    nearest date within :data:`JOIN_TOLERANCE_DAYS`. A pair that meets twice
    inside the window is matched in increasing date distance, one odds row per
    match. Prices are flipped when the row's ``player_a`` is tennis-data's
    loser; a row whose tennis-data winner disagrees with Sackmann's is dropped
    rather than trusted.
    """
    frame = matches.reset_index(drop=True).copy()
    for column in ("psw_a", "psl_a", "psw_b", "psl_b", "b365_a", "b365_b"):
        frame[column] = np.nan
    frame["series"] = ""
    frame["join_days"] = np.nan

    odds_by_pair: dict[tuple[str, str, str], list[int]] = {}
    for position, row in enumerate(odds.itertuples(index=False)):
        key = _pair_key(row.tour, row.winner_name, row.loser_name)
        odds_by_pair.setdefault(key, []).append(position)
    odds_dates = odds["date"].to_numpy()
    odds_winner = odds["winner_name"].to_numpy()
    odds_values = odds[["psw", "psl", "b365w", "b365l"]].to_numpy(dtype=float)
    odds_series = (
        odds["series"].to_numpy()
        if "series" in odds.columns
        else np.array([""] * len(odds), dtype=object)
    )

    matched = 0
    mismatch = 0
    candidates_by_pair: dict[tuple[str, str, str], list[tuple[int, int, int]]] = {}
    for position, row in enumerate(frame.itertuples(index=False)):
        key = _pair_key(row.tour, row.winner_name, row.loser_name)
        available = odds_by_pair.get(key)
        if not available:
            continue
        date = np.datetime64(pd.Timestamp(row.date))
        for odds_position in available:
            delta = int(abs((date - odds_dates[odds_position]) / np.timedelta64(1, "D")))
            if delta <= JOIN_TOLERANCE_DAYS:
                candidates_by_pair.setdefault(key, []).append(
                    (delta, position, odds_position)
                )
    used_odds: set[int] = set()
    for key, candidates in candidates_by_pair.items():
        for delta, position, odds_position in sorted(candidates):
            if odds_position in used_odds:
                continue
            if not np.isnan(frame.at[position, "join_days"]):
                continue
            winner = frame.at[position, "winner_name"]
            if str(odds_winner[odds_position]) != str(winner):
                mismatch += 1
                used_odds.add(odds_position)
                continue
            psw, psl, b365w, b365l = odds_values[odds_position]
            loser = frame.at[position, "loser_name"]
            player_a = sorted((str(winner), str(loser)))[0]
            if player_a == str(winner):
                frame.at[position, "psw_a"] = psw
                frame.at[position, "psl_a"] = psl
                frame.at[position, "b365_a"] = b365w
                frame.at[position, "b365_b"] = b365l
            else:
                frame.at[position, "psw_a"] = psl
                frame.at[position, "psl_a"] = psw
                frame.at[position, "b365_a"] = b365l
                frame.at[position, "b365_b"] = b365w
            frame.at[position, "psw_b"] = frame.at[position, "psl_a"]
            frame.at[position, "psl_b"] = frame.at[position, "psw_a"]
            frame.at[position, "series"] = str(odds_series[odds_position] or "")
            frame.at[position, "join_days"] = float(delta)
            used_odds.add(odds_position)
            matched += 1

    valid = frame[["psw_a", "psl_a"]].notna().all(axis=1)
    valid_b365 = frame[["b365_a", "b365_b"]].notna().all(axis=1)
    by_year: dict[int, dict[str, int]] = {}
    if len(odds):
        odds_per_year = odds["date"].dt.year.value_counts()
        years_with_odds = {
            int(year) for year, count in odds_per_year.items() if count >= 100
        }
        for year, group in frame.groupby(frame["date"].dt.year):
            if int(year) not in years_with_odds:
                continue
            by_year[int(year)] = {
                "sackmann": int(len(group)),
                "with_pinnacle": int(
                    group[["psw_a", "psl_a"]].notna().all(axis=1).sum()
                ),
            }
    covered = sum(entry["with_pinnacle"] for entry in by_year.values())
    covered_n = sum(entry["sackmann"] for entry in by_year.values())
    summary = {
        "sackmann": int(len(frame)),
        "odds_rows": int(len(odds)),
        "joined": int(matched),
        "with_pinnacle": int(valid.sum()),
        "with_b365": int(valid_b365.sum()),
        "coverage": float(valid.sum() / len(frame)) if len(frame) else 0.0,
        "coverage_odds_years": float(covered / covered_n) if covered_n else 0.0,
        "orientation_mismatch": int(mismatch),
        "mean_join_days": float(frame.loc[valid, "join_days"].mean())
        if valid.any()
        else None,
        "by_year": by_year,
    }
    return frame, summary


def walk_forward(
    rows: pd.DataFrame,
    first_season: int = FIRST_SEASON,
    last_season: int = LAST_SEASON,
    min_train: int = MIN_TRAIN_ROWS,
) -> pd.DataFrame:
    """Refit per tour and season on strictly prior matches, predict the season."""
    outputs: list[pd.DataFrame] = []
    for tour, tour_rows in rows.groupby("tour", sort=True):
        tour_rows = tour_rows.sort_values("date", kind="stable").reset_index(
            drop=True
        )
        for year in range(first_season, last_season + 1):
            start = pd.Timestamp(f"{year}-01-01")
            end = pd.Timestamp(f"{year + 1}-01-01")
            train = tour_rows[tour_rows["date"] < start]
            test = tour_rows[
                (tour_rows["date"] >= start) & (tour_rows["date"] < end)
            ]
            if len(train) < min_train or test.empty:
                continue
            model = Pipeline(
                [
                    ("scale", StandardScaler()),
                    ("logit", LogisticRegression(C=1.0, max_iter=5000)),
                ]
            )
            model.fit(
                train[FEATURES].to_numpy(dtype=float),
                train["target"].to_numpy(dtype=int),
            )
            predicted = test.copy()
            predicted["p_model"] = model.predict_proba(
                test[FEATURES].to_numpy(dtype=float)
            )[:, 1]
            predicted["season"] = year
            predicted["train_n"] = len(train)
            outputs.append(predicted)
    if not outputs:
        return pd.DataFrame()
    return pd.concat(outputs, ignore_index=True)


def _devig(
    price_a: pd.Series, price_b: pd.Series
) -> tuple[pd.Series, pd.Series]:
    """Proportional two-way de-vig and overround, NaN where a price is unusable."""
    first = pd.to_numeric(price_a, errors="coerce").astype(float)
    second = pd.to_numeric(price_b, errors="coerce").astype(float)
    usable = (first > 1.0) & (second > 1.0)
    implied_a = 1.0 / first
    implied_b = 1.0 / second
    return (
        (implied_a / (implied_a + implied_b)).where(usable),
        (implied_a + implied_b).where(usable),
    )


def attach_market(frame: pd.DataFrame) -> pd.DataFrame:
    """Add the de-vigged Pinnacle close for ``player_a``.

    Tennis is two-way, so proportional de-vig is just
    ``(1/psw) / (1/psw + 1/psl)`` -- there is no draw to absorb the margin.
    """
    result = frame.copy()
    close, overround = _devig(result["psw_a"], result["psl_a"])
    result["p_close"] = close
    result["overround"] = overround
    result["favourite_price"] = (
        pd.concat(
            [
                pd.to_numeric(result["psw_a"], errors="coerce"),
                pd.to_numeric(result["psl_a"], errors="coerce"),
            ],
            axis=1,
        )
        .min(axis=1)
        .where(overround.notna())
    )
    return result


def attach_soft_book(frame: pd.DataFrame, book: str = "b365") -> pd.DataFrame:
    """Add the de-vigged Bet365 close and the soft-book overround.

    Bet365 is the soft book used as the executable price. Pinnacle remains the
    sharp reference only.
    """
    if book != "b365":
        raise ValueError("the only supported soft book is b365")
    result = frame.copy()
    fair, overround = _devig(result["b365_a"], result["b365_b"])
    result["p_b365"] = fair
    result["b365_overround"] = overround
    return result


def tournament_level(series: Any) -> str:
    """Coarse tournament level from the tennis-data ``Series``/``Tier`` text.

    ATP workbooks use ``Series`` (``ATP250``, ``Masters 1000``, ``Masters Cup``),
    WTA workbooks use ``Tier`` (``International``, ``Premier``, ``WTA1000``).
    A handful of WTA rows carry a corrupted tier such as ``WTA252``, so the
    numeric suffix is rounded down to the nearest real tier rather than kept as
    its own level.
    """
    text = str(series or "").strip()
    lowered = text.lower()
    if not lowered:
        return "unknown"
    if "grand slam" in lowered:
        return "Grand Slam"
    if "masters cup" in lowered or "championship" in lowered:
        return "Finals"
    numbered = re.search(r"(?:atp|wta)\s*(\d{3,4})", lowered)
    if numbered is not None:
        tier = int(numbered.group(1))
        if tier >= 1000:
            return "1000"
        if tier >= 500:
            return "500"
        return "250"
    if "1000" in lowered or "masters" in lowered:
        return "1000"
    if "premier" in lowered:
        return "Premier"
    if "500" in lowered:
        return "500"
    if "250" in lowered or "international" in lowered:
        return "250"
    return text


def select_bets(frame: pd.DataFrame, settlement: str = "b365") -> pd.DataFrame:
    """Apply the fixed soft-book value rule and settle one flat bet per match.

    The trigger never moves: the side with the higher ``p_model * b365 price``
    wins, its product must exceed 1.0, and the model probability must beat the
    de-vigged *Bet365* probability (the soft book, not Pinnacle). ``settlement``
    only changes the price the bet is paid at -- ``'ps'`` is the control that
    asks how much of the result is the book rather than the model.
    """
    if settlement not in ("b365", "ps"):
        raise ValueError("settlement must be 'b365' or 'ps'")
    price_a = pd.to_numeric(frame["b365_a"], errors="coerce").to_numpy(dtype=float)
    price_b = pd.to_numeric(frame["b365_b"], errors="coerce").to_numpy(dtype=float)
    model = pd.to_numeric(frame["p_model"], errors="coerce").to_numpy(dtype=float)
    fair_a = pd.to_numeric(frame["p_b365"], errors="coerce").to_numpy(dtype=float)
    target = frame["target"].to_numpy(dtype=float)

    product_a = model * price_a
    product_b = (1.0 - model) * price_b
    side_a = np.nan_to_num(product_a, nan=-np.inf) >= np.nan_to_num(
        product_b, nan=-np.inf
    )
    if settlement == "ps":
        pay_a = pd.to_numeric(frame["psw_a"], errors="coerce").to_numpy(dtype=float)
        pay_b = pd.to_numeric(frame["psl_a"], errors="coerce").to_numpy(dtype=float)
    else:
        pay_a, pay_b = price_a, price_b
    price = np.where(side_a, pay_a, pay_b)
    product = np.where(side_a, product_a, product_b)
    model_side = np.where(side_a, model, 1.0 - model)
    fair_side = np.where(side_a, fair_a, 1.0 - fair_a)
    won = np.where(side_a, target == 1, target == 0)

    usable = (
        np.isfinite(price_a)
        & np.isfinite(price_b)
        & np.isfinite(fair_a)
        & np.isfinite(model)
        & (price_a > 1.0)
        & (price_b > 1.0)
        & (price > 1.0)
    )
    selected = usable & (product > 1.0) & (model_side > fair_side)

    metadata = [
        column
        for column in (
            "match_key",
            "date",
            "season",
            "tour",
            "series",
            "level",
            "surface",
            "player_a",
            "player_b",
            "has_pinnacle",
        )
        if column in frame.columns
    ]
    bets = frame.loc[selected, metadata].copy()
    bets["side"] = np.where(side_a[selected], "a", "b")
    bets["price"] = price[selected]
    bets["model_prob"] = model_side[selected]
    bets["fair_prob"] = fair_side[selected]
    bets["edge"] = bets["model_prob"] - bets["fair_prob"]
    bets["won"] = won[selected]
    bets["profit"] = np.where(bets["won"], bets["price"] - 1.0, -1.0)
    return bets.reset_index(drop=True)


def summarize_bets(bets: pd.DataFrame) -> dict[str, Any]:
    """ROI, its standard error, hit rate and the mean claimed edge."""
    if bets.empty:
        return {
            "n": 0,
            "roi": None,
            "se": None,
            "ci95": None,
            "hit_rate": None,
            "mean_edge_pp": None,
            "median_edge_pp": None,
            "mean_price": None,
            "mean_implied_prob": None,
            "mean_model_prob": None,
            "mean_fair_prob": None,
        }
    profit = bets["profit"].to_numpy(dtype=float)
    count = len(profit)
    roi = float(profit.mean())
    spread = float(profit.std(ddof=1)) if count > 1 else 0.0
    standard_error = spread / math.sqrt(count) if count > 1 else None
    edge = bets["edge"].to_numpy(dtype=float) * 100.0
    return {
        "n": int(count),
        "roi": roi,
        "se": standard_error,
        "ci95": (
            [roi - 1.96 * standard_error, roi + 1.96 * standard_error]
            if standard_error is not None
            else None
        ),
        "hit_rate": float(bets["won"].mean()),
        "mean_edge_pp": float(edge.mean()),
        "median_edge_pp": float(np.median(edge)),
        "mean_price": float(bets["price"].mean()),
        "mean_implied_prob": float((1.0 / bets["price"]).mean()),
        "mean_model_prob": float(bets["model_prob"].mean()),
        "mean_fair_prob": float(bets["fair_prob"].mean()),
    }


def _split_summary(bets: pd.DataFrame, column: str) -> dict[str, Any]:
    return {
        str(label): summarize_bets(group)
        for label, group in bets.groupby(column, sort=True)
    }


def evaluate_roi(
    frame: pd.DataFrame, margin_pp: float = 2.60
) -> dict[str, Any]:
    """ROI of the fixed value rule at Bet365, with Pinnacle as the control.

    ``margin_pp`` is the per-side margin the book is charging (Unibet main tour
    is 5.21% overround = 2.60% per side); the mean selected edge is compared to
    it directly, because a de-vigged edge has to clear the margin to survive.
    """
    soft = attach_soft_book(frame)
    soft["level"] = (
        soft["series"].map(tournament_level)
        if "series" in soft.columns
        else "unknown"
    )
    soft["has_pinnacle"] = soft["p_close"].notna()
    bets = select_bets(soft, "b365")
    control = select_bets(soft, "ps")
    b365_both = (
        pd.to_numeric(soft["b365_a"], errors="coerce").gt(1.0)
        & pd.to_numeric(soft["b365_b"], errors="coerce").gt(1.0)
    )
    overround = soft.loc[b365_both, "b365_overround"]
    pinnacle_absent = bets[~bets["has_pinnacle"]]
    return {
        "margin_pp": margin_pp,
        "coverage": {
            "n": int(len(soft)),
            "b365_both": int(b365_both.sum()),
            "b365_coverage": float(b365_both.mean()) if len(soft) else 0.0,
            "pinnacle_both": int(soft["p_close"].notna().sum()),
            "b365_only": int((b365_both & soft["p_close"].isna()).sum()),
            "b365_overround_median": float(overround.median()) if len(overround) else None,
            "b365_per_side_margin_pp": float((overround.median() - 1) / 2 * 100)
            if len(overround)
            else None,
            "by_year": {
                str(year): {
                    "n": int(len(group)),
                    "b365_both": int(
                        (
                            pd.to_numeric(group["b365_a"], errors="coerce").gt(1.0)
                            & pd.to_numeric(group["b365_b"], errors="coerce").gt(1.0)
                        ).sum()
                    ),
                }
                for year, group in soft.groupby("season", sort=True)
            },
        },
        "b365": {
            "all": summarize_bets(bets),
            "by_tour": _split_summary(bets, "tour"),
            "by_season": _split_summary(bets, "season"),
            "by_level": _split_summary(bets, "level"),
        },
        "b365_pinnacle_absent": summarize_bets(pinnacle_absent),
        "pinnacle_control": {
            "all": summarize_bets(control),
            "by_tour": _split_summary(control, "tour"),
            "by_season": _split_summary(control, "season"),
            "by_level": _split_summary(control, "level"),
        },
    }


def _fit_logit(
    y: np.ndarray, x_close: np.ndarray, x_model: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """IRLS for ``y ~ 1 + x_close + x_model`` with a cluster-robust covariance.

    Each row is one match, so the cluster sums reduce to the usual robust
    sandwich; keeping the cluster form makes the estimator explicit and lets a
    split be clustered on a coarser key without changing the code.
    """
    design = np.column_stack(
        [np.ones(len(y), dtype=float), x_close, x_model]
    )
    beta = np.zeros(design.shape[1], dtype=float)
    for _ in range(100):
        eta = design @ beta
        probability = 1.0 / (1.0 + np.exp(-eta))
        weights = probability * (1.0 - probability)
        hessian = design.T @ (design * weights[:, None])
        gradient = design.T @ (y - probability)
        step = np.linalg.solve(hessian, gradient)
        beta += step
        if float(np.max(np.abs(step))) < 1e-10:
            break
    eta = design @ beta
    probability = 1.0 / (1.0 + np.exp(-eta))
    weights = probability * (1.0 - probability)
    hessian = design.T @ (design * weights[:, None])
    bread = np.linalg.inv(hessian)
    score = design * (y - probability)[:, None]
    meat = score.T @ score
    count = len(y)
    covariance = bread @ meat @ bread * (count / max(1, count - 1))
    return beta, covariance


def _guardrail_frame(frame: pd.DataFrame) -> dict[str, Any]:
    subset = frame.dropna(subset=["p_model", "p_close", "target"]).copy()
    if len(subset) < 30:
        return {"n": int(len(subset)), "coef": None, "ci": None}
    y = subset["target"].to_numpy(dtype=float)
    x_close = _logit(subset["p_close"].to_numpy(dtype=float))
    x_model = _logit(subset["p_model"].to_numpy(dtype=float))
    if float(np.std(x_close)) == 0.0 or float(np.std(x_model)) == 0.0:
        return {"n": int(len(subset)), "coef": None, "ci": None}
    beta, covariance = _fit_logit(y, x_close, x_model)
    standard_error = float(math.sqrt(max(0.0, covariance[2, 2])))
    degrees = max(1, len(subset) - 1)
    half = float(stats.t.ppf(0.975, degrees) * standard_error)
    coefficient = float(beta[2])
    p_value = (
        float(2.0 * stats.t.sf(abs(coefficient / standard_error), degrees))
        if standard_error > 0
        else None
    )
    model_probability = np.clip(
        subset["p_model"].to_numpy(dtype=float), 1e-6, 1 - 1e-6
    )
    close_probability = np.clip(
        subset["p_close"].to_numpy(dtype=float), 1e-6, 1 - 1e-6
    )
    return {
        "n": int(len(subset)),
        "coef": coefficient,
        "se": standard_error,
        "ci": [coefficient - half, coefficient + half],
        "p_value": p_value,
        "coef_close": float(beta[1]),
        "model_log_loss": float(log_loss(y, model_probability, labels=[0, 1])),
        "close_log_loss": float(log_loss(y, close_probability, labels=[0, 1])),
        "model_brier": float(brier_score_loss(y, model_probability)),
        "close_brier": float(brier_score_loss(y, close_probability)),
        "mean_overround": float(subset["overround"].mean()),
    }


def _guardrail_splits(frame: pd.DataFrame) -> dict[str, Any]:
    splits: dict[str, Any] = {"all": _guardrail_frame(frame)}
    for tour, group in frame.groupby("tour", sort=True):
        splits[str(tour)] = _guardrail_frame(group)
    surface_splits: dict[str, Any] = {}
    for surface, group in frame.groupby("surface", sort=True):
        surface_splits[str(surface)] = _guardrail_frame(group)
    price = pd.cut(
        frame["favourite_price"],
        bins=PRICE_EDGES,
        labels=PRICE_LABELS,
        right=False,
    )
    price_splits: dict[str, Any] = {
        label: {"n": 0, "coef": None, "ci": None} for label in PRICE_LABELS
    }
    for label, group in frame.groupby(price, observed=True, sort=True):
        price_splits[str(label)] = _guardrail_frame(group)
    return {
        "splits": splits,
        "by_surface": surface_splits,
        "by_price": price_splits,
    }


def _season_table(frame: pd.DataFrame) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for season, group in frame.groupby("season", sort=True):
        odds = group.dropna(subset=["p_close"])
        entry: dict[str, Any] = {
            "season": int(season),
            "n": int(len(group)),
            "n_odds": int(len(odds)),
            "model_log_loss_all": float(
                log_loss(
                    group["target"].to_numpy(dtype=int),
                    np.clip(group["p_model"].to_numpy(dtype=float), 1e-6, 1 - 1e-6),
                    labels=[0, 1],
                )
            ),
            "model_log_loss": None,
            "close_log_loss": None,
            "model_brier": None,
            "close_brier": None,
        }
        if len(odds) >= 30:
            y = odds["target"].to_numpy(dtype=float)
            model = np.clip(odds["p_model"].to_numpy(dtype=float), 1e-6, 1 - 1e-6)
            close = np.clip(odds["p_close"].to_numpy(dtype=float), 1e-6, 1 - 1e-6)
            entry["model_log_loss"] = float(log_loss(y, model, labels=[0, 1]))
            entry["close_log_loss"] = float(log_loss(y, close, labels=[0, 1]))
            entry["model_brier"] = float(brier_score_loss(y, model))
            entry["close_brier"] = float(brier_score_loss(y, close))
        rows.append(entry)
    return rows


def evaluate(frame: pd.DataFrame) -> dict[str, Any]:
    """Guardrail, per-season metrics and splits over out-of-sample matches."""
    if frame.empty:
        return {
            "n": 0,
            "n_odds": 0,
            "by_tour": {},
            "seasons": [],
            "guardrail": {"splits": {}, "by_surface": {}, "by_price": {}},
            "roi": None,
        }
    with_market = attach_market(frame)
    guardrail = _guardrail_splits(with_market)
    roi = evaluate_roi(with_market)
    return {
        "n": int(len(with_market)),
        "n_odds": int(with_market["p_close"].notna().sum()),
        "by_tour": {
            str(tour): int(len(group))
            for tour, group in with_market.groupby("tour", sort=True)
        },
        "seasons": _season_table(with_market),
        "guardrail": guardrail,
        "roi": roi,
    }


def run(
    ctx: AppContext,
    *,
    years: list[int] | tuple[int, int] | None = None,
    half_life_days: float = HALF_LIFE_DAYS,
    first_season: int = FIRST_SEASON,
    last_season: int = LAST_SEASON,
) -> dict[str, Any]:
    """Download, join, price and evaluate the tennis model end to end.

    ``years`` is the tennis-data odds range; a ``(start, end)`` pair is
    inclusive. It defaults to 2004-2026, the range tennis-data serves; years
    published only as ``.xls`` are skipped by the downloader.
    """
    if years is None:
        year_list = list(range(2004, 2027))
    elif isinstance(years, tuple):
        year_list = list(range(int(years[0]), int(years[1]) + 1))
    else:
        year_list = [int(year) for year in years]

    download_sackmann(ctx)
    matches = load_matches(ctx)
    canonical = {
        str(tour): set(group["winner_name"]) | set(group["loser_name"])
        for tour, group in matches.groupby("tour", sort=True)
    }
    download_tennisdata(ctx, years=year_list)
    odds = load_odds(ctx, canonical)
    joined, join_summary = join_odds(matches, odds)
    features = build_feature_rows(joined, half_life_days=half_life_days)
    predictions = walk_forward(
        features, first_season=first_season, last_season=last_season
    )
    result = evaluate(predictions)
    payload: dict[str, Any] = {
        "version": VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "features": FEATURES,
        "half_life_days": half_life_days,
        "join": join_summary,
        "walk_forward": {
            "first_season": first_season,
            "last_season": last_season,
            "n": int(len(predictions)),
        },
        **result,
    }
    _print_report(payload)
    return payload


def _format_interval(entry: dict[str, Any]) -> str:
    if entry.get("coef") is None:
        return f"n={entry['n']} coef=n/a"
    low, high = entry["ci"]
    return (
        f"n={entry['n']} coef={entry['coef']:+.4f} "
        f"ci=[{low:+.4f}, {high:+.4f}]"
    )


def _format_roi(entry: dict[str, Any]) -> str:
    if not entry.get("n"):
        return f"n=0 roi=n/a"
    se = entry["se"]
    interval = "" if se is None else f" se={se:.4f}"
    return (
        f"n={entry['n']:6d} roi={entry['roi']:+.4f}{interval} "
        f"hit={entry['hit_rate']:.3f} edge={entry['mean_edge_pp']:+.2f}pp "
        f"price={entry['mean_price']:.2f}"
    )


def _print_roi(payload: dict[str, Any]) -> None:
    roi = payload.get("roi")
    if not roi:
        return
    coverage = roi["coverage"]
    print(
        "roi coverage: rows={n} b365_both={b365_both} "
        "({b365_coverage:.1%}) pinnacle_both={pinnacle_both} "
        "b365_only={b365_only} b365_overround_median="
        "{b365_overround_median} b365_per_side_margin_pp="
        "{b365_per_side_margin_pp}".format(**coverage)
    )
    print(f"roi at bet365 (margin bar {roi['margin_pp']:.2f}pp per side):")
    for label, entry in roi["b365"].items():
        if isinstance(entry, dict) and "n" in entry:
            print(f"  {label:16s} {_format_roi(entry)}")
        else:
            print(f"  {label}:")
            for key, value in entry.items():
                print(f"    {key:14s} {_format_roi(value)}")
    print("same bets settled at pinnacle (control):")
    for label, entry in roi["pinnacle_control"].items():
        if isinstance(entry, dict) and "n" in entry:
            print(f"  {label:16s} {_format_roi(entry)}")
        else:
            print(f"  {label}:")
            for key, value in entry.items():
                print(f"    {key:14s} {_format_roi(value)}")
    print(f"b365-only (no pinnacle): {_format_roi(roi['b365_pinnacle_absent'])}")


def _print_report(payload: dict[str, Any]) -> None:
    join = payload["join"]
    print(
        "tennis-eval join: sackmann={sackmann} odds_rows={odds_rows} "
        "joined={joined} coverage={coverage:.1%} "
        "coverage_odds_years={coverage_odds_years:.1%} "
        "mismatch={orientation_mismatch} "
        "mean_join_days={mean_join_days}".format(**join)
    )
    print(
        f"tennis-eval oos: n={payload['n']} with_pinnacle={payload['n_odds']} "
        f"by_tour={payload['by_tour']}"
    )
    print(
        f"{'season':>6}  {'n':>6}  {'n_odds':>6}  {'model_ll':>8}  "
        f"{'close_ll':>8}  {'model_brier':>11}  {'close_brier':>11}"
    )
    for row in payload["seasons"]:
        if row["model_log_loss"] is None:
            values = f"{'n/a':>8}  {'n/a':>8}  {'n/a':>11}  {'n/a':>11}"
        else:
            values = (
                f"{row['model_log_loss']:>8.4f}  {row['close_log_loss']:>8.4f}  "
                f"{row['model_brier']:>11.4f}  {row['close_brier']:>11.4f}"
            )
        print(f"{row['season']:>6}  {row['n']:>6}  {row['n_odds']:>6}  {values}")
    guardrail = payload["guardrail"]
    print("guardrail (coefficient on logit(model)):")
    for label, entry in guardrail["splits"].items():
        print(f"  {label:10s} {_format_interval(entry)}")
    for label, entry in guardrail["by_surface"].items():
        print(f"  {label:10s} {_format_interval(entry)}")
    for label, entry in guardrail["by_price"].items():
        print(f"  {label:10s} {_format_interval(entry)}")
    _print_roi(payload)
