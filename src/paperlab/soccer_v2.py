from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor

from .config import AppContext
from .football_data import _read_csv
from .resolver import NameResolver
from .soccer import DIVISIONS, SOCCER_ALIASES, _season_codes, download_soccer

VERSION = "soccer-dc-v2.0"
RHO_GRID = np.arange(-0.20, 0.101, 0.01)
MAX_GOALS = 10


def _numeric(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    return pd.to_numeric(frame[column], errors="coerce")


def load_soccer_rich(
    ctx: AppContext, leagues: list[str] | None = None
) -> dict[str, pd.DataFrame]:
    """Load football-data CSVs with goals, xG and opening/closing 1X2 odds."""
    result: dict[str, pd.DataFrame] = {}
    for league in ctx.config.data.soccer_leagues if leagues is None else leagues:
        frames: list[pd.DataFrame] = []
        for path in sorted((ctx.raw_dir / "football").glob(f"{league}_*.csv")):
            raw = _read_csv(path)
            if raw is None:
                continue
            if not {"HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(raw.columns):
                continue
            frame = pd.DataFrame(
                {
                    "date": pd.to_datetime(
                        raw.get("Date"),
                        dayfirst=True,
                        errors="coerce",
                        format="mixed",
                    ),
                    "home_team": raw["HomeTeam"].astype(str).str.strip(),
                    "away_team": raw["AwayTeam"].astype(str).str.strip(),
                    "home_goals": pd.to_numeric(raw["FTHG"], errors="coerce"),
                    "away_goals": pd.to_numeric(raw["FTAG"], errors="coerce"),
                    "home_xg": _numeric(raw, "HxG"),
                    "away_xg": _numeric(raw, "AxG"),
                    "home_shots": _numeric(raw, "HS"),
                    "away_shots": _numeric(raw, "AS"),
                    "home_sot": _numeric(raw, "HST"),
                    "away_sot": _numeric(raw, "AST"),
                    "open_home": _numeric(raw, "B365H").fillna(_numeric(raw, "AvgH")),
                    "open_draw": _numeric(raw, "B365D").fillna(_numeric(raw, "AvgD")),
                    "open_away": _numeric(raw, "B365A").fillna(_numeric(raw, "AvgA")),
                    "close_home": _numeric(raw, "B365CH").fillna(_numeric(raw, "AvgCH")),
                    "close_draw": _numeric(raw, "B365CD").fillna(_numeric(raw, "AvgCD")),
                    "close_away": _numeric(raw, "B365CA").fillna(_numeric(raw, "AvgCA")),
                }
            )
            frame = frame.dropna(
                subset=["date", "home_team", "away_team", "home_goals", "away_goals"]
            )
            frame["league"] = league
            frames.append(frame)
        if frames:
            result[league] = (
                pd.concat(frames, ignore_index=True)
                .sort_values(["date", "home_team", "away_team"])
                .reset_index(drop=True)
            )
    return result


def _implied(row: pd.Series, prefix: str) -> np.ndarray | None:
    values = np.array(
        [row.get(f"{prefix}_home"), row.get(f"{prefix}_draw"), row.get(f"{prefix}_away")],
        dtype=float,
    )
    if np.any(~np.isfinite(values)) or np.any(values <= 1.0):
        return None
    raw = 1.0 / values
    return raw / raw.sum()


def _rest_days(last: datetime | None, current: datetime) -> float:
    if last is None:
        return 7.0
    return float(min(14.0, max(0.0, (current - last).days)))


def _design_row(
    team_index: dict[str, int],
    team: str,
    opponent: str,
    home: int,
    rest_diff: float,
    team_count: int,
) -> np.ndarray:
    row = np.zeros(2 * team_count + 2, dtype=float)
    row[team_index[team]] = 1.0
    row[team_count + team_index[opponent]] = 1.0
    row[-2] = float(home)
    row[-1] = float(rest_diff)
    return row


def _fit_poisson(
    frame: pd.DataFrame,
    cutoff: pd.Timestamp | None,
    alpha: float = 0.20,
) -> dict[str, Any]:
    train = frame if cutoff is None else frame[frame["date"] <= cutoff]
    if train.empty:
        raise RuntimeError("No training rows")
    teams = sorted(set(train["home_team"]) | set(train["away_team"]))
    index = {team: i for i, team in enumerate(teams)}
    last_dates: dict[str, datetime] = {}
    x_rows: list[np.ndarray] = []
    y_values: list[float] = []
    weights: list[float] = []
    match_rows: list[tuple[float, float, float, float, int, int]] = []
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)

    for row in train.sort_values("date").itertuples(index=False):
        date = pd.Timestamp(row.date)
        home_last = last_dates.get(row.home_team)
        away_last = last_dates.get(row.away_team)
        rest_home = _rest_days(home_last, date)
        rest_away = _rest_days(away_last, date)
        rest_diff = rest_home - rest_away
        weight = max(0.05, 0.5 ** (max(0.0, (now - date).days) / 540.0))
        home_row = _design_row(
            index, row.home_team, row.away_team, 1, rest_diff, len(teams)
        )
        away_row = _design_row(
            index, row.away_team, row.home_team, 0, -rest_diff, len(teams)
        )
        x_rows.extend([home_row, away_row])
        home_target = (
            0.7 * float(row.home_xg) + 0.3 * float(row.home_goals)
            if pd.notna(getattr(row, "home_xg", np.nan))
            else float(row.home_goals)
        )
        away_target = (
            0.7 * float(row.away_xg) + 0.3 * float(row.away_goals)
            if pd.notna(getattr(row, "away_xg", np.nan))
            else float(row.away_goals)
        )
        y_values.extend([home_target, away_target])
        weights.extend([weight, weight])
        match_rows.append(
            (
                rest_diff,
                weight,
                float(row.home_goals),
                float(row.away_goals),
                index[row.home_team],
                index[row.away_team],
            )
        )
        last_dates[row.home_team] = date
        last_dates[row.away_team] = date

    model = PoissonRegressor(alpha=min(alpha, 0.05), max_iter=2000)
    model.fit(
        np.vstack(x_rows),
        np.array(y_values),
        sample_weight=np.array(weights),
    )
    coefficients = np.asarray(model.coef_, dtype=float)
    team_count = len(teams)
    state = {
        "version": VERSION,
        "teams": teams,
        "attack": {
            team: float(coefficients[i]) for team, i in index.items()
        },
        "defense": {
            team: float(coefficients[team_count + i])
            for team, i in index.items()
        },
        "intercept": float(model.intercept_),
        "home_coefficient": float(coefficients[-2]),
        "rest_coefficient": float(coefficients[-1]),
        "rho": -0.03,
        "last_dates": {
            team: value.date().isoformat() for team, value in last_dates.items()
        },
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train_rows": int(len(train)),
        "teams_count": int(len(teams)),
    }
    state["rho"] = _fit_rho(state, train)
    return state


def _expected_goals(
    state: dict[str, Any],
    home: str,
    away: str,
    date: pd.Timestamp,
) -> tuple[float, float] | None:
    if home not in state["attack"] or away not in state["attack"]:
        return None
    last_dates = state.get("last_dates") or {}
    try:
        home_last = (
            datetime.fromisoformat(last_dates[home]).date() if home in last_dates else None
        )
        away_last = (
            datetime.fromisoformat(last_dates[away]).date() if away in last_dates else None
        )
    except ValueError:
        home_last = away_last = None
    current = date.date()
    rest_diff = _rest_days(home_last, current) - _rest_days(away_last, current)
    log_home = (
        state["intercept"]
        + state["attack"][home]
        + state["defense"][away]
        + state["home_coefficient"]
        + state["rest_coefficient"] * rest_diff
    )
    log_away = (
        state["intercept"]
        + state["attack"][away]
        + state["defense"][home]
        - state["rest_coefficient"] * rest_diff
    )
    return max(0.05, math.exp(log_home)), max(0.05, math.exp(log_away))


def _tau(home_goals: int, away_goals: int, home_rate: float, away_rate: float, rho: float) -> float:
    if home_goals == 0 and away_goals == 0:
        return 1.0 - home_rate * away_rate * rho
    if home_goals == 0 and away_goals == 1:
        return 1.0 + home_rate * rho
    if home_goals == 1 and away_goals == 0:
        return 1.0 + away_rate * rho
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def _score_matrix(home_rate: float, away_rate: float, rho: float) -> np.ndarray:
    matrix = np.zeros((MAX_GOALS + 1, MAX_GOALS + 1), dtype=float)
    for home_goals in range(MAX_GOALS + 1):
        for away_goals in range(MAX_GOALS + 1):
            home_p = poisson.pmf(home_goals, home_rate)
            away_p = poisson.pmf(away_goals, away_rate)
            tau = _tau(home_goals, away_goals, home_rate, away_rate, rho)
            matrix[home_goals, away_goals] = max(0.0, tau * home_p * away_p)
    total = matrix.sum()
    if total <= 0:
        return matrix
    return matrix / total


def _fit_rho(state: dict[str, Any], train: pd.DataFrame) -> float:
    best_rho = -0.03
    best_score = -np.inf
    for rho in RHO_GRID:
        log_likelihood = 0.0
        valid = True
        for row in train.itertuples(index=False):
            expected = _expected_goals(
                state, row.home_team, row.away_team, pd.Timestamp(row.date)
            )
            if expected is None:
                continue
            home_rate, away_rate = expected
            tau = _tau(
                int(row.home_goals), int(row.away_goals), home_rate, away_rate, float(rho)
            )
            if tau <= 0:
                valid = False
                break
            log_likelihood += math.log(tau)
        if valid and log_likelihood > best_score:
            best_score = log_likelihood
            best_rho = float(rho)
    return best_rho


def _predict_probs(state: dict[str, Any], home: str, away: str, date: pd.Timestamp) -> dict[str, float] | None:
    expected = _expected_goals(state, home, away, date)
    if expected is None:
        return None
    matrix = _score_matrix(expected[0], expected[1], float(state.get("rho", -0.03)))
    home_prob = float(np.tril(matrix, -1).sum())
    draw_prob = float(np.trace(matrix))
    away_prob = float(np.triu(matrix, 1).sum())
    total = home_prob + draw_prob + away_prob
    if total <= 0:
        return None
    return {
        "home": home_prob / total,
        "draw": draw_prob / total,
        "away": away_prob / total,
    }


def _market_fair(row: pd.Series, prefix: str) -> np.ndarray | None:
    return _implied(row, prefix)


def _backtest(
    frame: pd.DataFrame,
    state: dict[str, Any],
    ctx: AppContext,
) -> dict[str, Any]:
    test = frame[frame["date"] >= pd.Timestamp(ctx.config.model.calibration_test_start)]
    test = test[test["date"] <= pd.Timestamp(ctx.config.model.calibration_test_end)]
    if test.empty:
        return {"n": 0}
    model_ll = []
    market_ll = []
    model_brier = []
    market_brier = []
    picks = []
    for row in test.itertuples(index=False):
        probs = _predict_probs(state, row.home_team, row.away_team, pd.Timestamp(row.date))
        if probs is None:
            continue
        actual = 0 if row.home_goals == row.away_goals else (1 if row.home_goals > row.away_goals else 2)
        model_vector = np.array([probs["draw"], probs["home"], probs["away"]])
        fair = _market_fair(pd.Series(row._asdict()), "close")
        one_hot = np.zeros(3)
        one_hot[actual] = 1.0
        model_ll.append(-math.log(max(1e-9, model_vector[actual])))
        model_brier.append(float(np.sum((model_vector - one_hot) ** 2)))
        if fair is not None:
            market_vector = np.array([fair[1], fair[0], fair[2]])
            market_ll.append(-math.log(max(1e-9, market_vector[actual])))
            market_brier.append(float(np.sum((market_vector - one_hot) ** 2)))
            # Simulate a v2 selection at opening odds, evaluated against closing fair.
            open_values = np.array(
                [
                    getattr(row, "open_home", np.nan),
                    getattr(row, "open_draw", np.nan),
                    getattr(row, "open_away", np.nan),
                ],
                dtype=float,
            )
            if np.all(np.isfinite(open_values)) and np.all(open_values > 1.0):
                open_fair = 1.0 / open_values
                open_fair = open_fair / open_fair.sum()
                model_order = np.array([probs["home"], probs["draw"], probs["away"]])
                edges = model_order - open_fair
                index = int(np.argmax(edges))
                entry = 1.0 / open_values[index]
                fee = 0.07 * (1.0 - entry)
                ev = model_order[index] * (1.0 / entry - 1.0) - (1.0 - model_order[index]) - fee
                if (
                    entry >= 0.10
                    and entry <= 0.90
                    and edges[index] >= 0.05
                    and ev >= 0.03
                ):
                    won = index == actual
                    payout = (1.0 / entry) if won else 0.0
                    profit = payout - 1.0 - fee
                    closing_price = float(fair[index])
                    picks.append(
                        {
                            "entry": entry,
                            "close": closing_price,
                            "clv": closing_price - entry,
                            "won": won,
                            "profit": profit,
                        }
                    )
    result = {
        "n": int(len(model_ll)),
        "model_log_loss": float(np.mean(model_ll)) if model_ll else None,
        "model_brier": float(np.mean(model_brier)) if model_brier else None,
        "market_n": int(len(market_ll)),
        "market_log_loss": float(np.mean(market_ll)) if market_ll else None,
        "market_brier": float(np.mean(market_brier)) if market_brier else None,
        "picks": int(len(picks)),
        "picks_staked": float(len(picks)),
        "picks_pnl": float(sum(item["profit"] for item in picks)),
        "picks_roi": float(sum(item["profit"] for item in picks) / len(picks))
        if picks
        else None,
        "picks_clv": float(np.mean([item["clv"] for item in picks])) if picks else None,
        "picks_wins": int(sum(1 for item in picks if item["won"])),
    }
    return result


def build_soccer_v2_model(
    ctx: AppContext,
    force: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    download_soccer(ctx, force=force)
    frames = load_soccer_rich(ctx)
    if not frames:
        raise RuntimeError("No soccer data available for v2.")
    results: dict[str, Any] = {}
    for league, frame in frames.items():
        try:
            train_cutoff = pd.Timestamp(ctx.config.model.calibration_train_end)
            backtest_state = _fit_poisson(frame, train_cutoff)
            backtest = _backtest(frame, backtest_state, ctx)
            live_state = _fit_poisson(frame, None)
            target = ctx.sport_model_dir("soccer_v2") / league
            target.mkdir(parents=True, exist_ok=True)
            (target / "state.json").write_text(
                json.dumps(live_state, indent=2), encoding="utf-8"
            )
            payload = {
                "version": VERSION,
                "league": league,
                "trained_at": live_state["trained_at"],
                "live_train_rows": live_state["train_rows"],
                "backtest": backtest,
            }
            (target / "backtest.json").write_text(
                json.dumps(payload, indent=2), encoding="utf-8"
            )
            results[league] = payload
            print(
                f"soccer-v2 {league} live_rows={live_state['train_rows']} "
                f"test_n={backtest.get('n')} "
                f"model_ll={backtest.get('model_log_loss')} "
                f"market_ll={backtest.get('market_log_loss')} "
                f"picks={backtest.get('picks')} roi={backtest.get('picks_roi')} "
                f"clv={backtest.get('picks_clv')}"
            )
        except Exception as error:  # noqa: BLE001 - one league should not stop others
            print(f"skip soccer-v2 {league}: {error}")
    if not results:
        raise RuntimeError("No soccer-v2 model could be built.")
    return results


class SoccerV2Model:
    version = VERSION

    def __init__(self, states: dict[str, dict[str, Any]]) -> None:
        self.states = states
        self.resolvers = {
            league: NameResolver(
                set(state["teams"]), extra_aliases=SOCCER_ALIASES
            )
            for league, state in states.items()
        }

    @classmethod
    def load(cls, ctx: AppContext) -> "SoccerV2Model | None":
        base = ctx.sport_model_dir("soccer_v2")
        if not base.exists():
            return None
        states: dict[str, dict[str, Any]] = {}
        for directory in sorted(path for path in base.iterdir() if path.is_dir()):
            path = directory / "state.json"
            if not path.exists():
                continue
            states[directory.name] = json.loads(path.read_text(encoding="utf-8"))
        if not states:
            return None
        return cls(states)

    def predict(
        self,
        league: str,
        home: str,
        away: str,
    ) -> dict[str, float] | None:
        state = self.states.get(league)
        resolver = self.resolvers.get(league)
        if state is None or resolver is None:
            return None
        resolved_home = resolver.resolve(home)
        resolved_away = resolver.resolve(away)
        if not resolved_home or not resolved_away or resolved_home == resolved_away:
            return None
        current = pd.Timestamp.now(tz="UTC").tz_localize(None)
        probabilities = _predict_probs(state, resolved_home, resolved_away, current)
        if probabilities is None:
            return None
        return probabilities
