"""Player-level (lineup-aware) football model and its feasibility test.

The team-level Poisson model carries no information beyond the closing price.
This module asks whether *who is on the pitch* adds anything, on the only free
data complete enough to try: StatsBomb open data.

Only one La Liga season (2015/16) is complete, so this is deliberately a
feasibility test. It fits a minutes-weighted player attack/defence model and
asks the same conditional-information question as every other market test:
does the model's probability survive controlling for the price?
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from sklearn.linear_model import PoissonRegressor

from .football_model import score_matrix

PROB_COLUMNS = [
    "match_id",
    "date",
    "home_team",
    "away_team",
    "p_home",
    "p_draw",
    "p_away",
]

_ALIASES = {
    # England
    "wolverhampton wanderers": "wolves",
    "manchester city": "man city",
    "manchester united": "man united",
    "newcastle united": "newcastle",
    "nottingham forest": "nottm forest",
    "nottm forest": "nottm forest",
    "tottenham hotspur": "tottenham",
    "brighton and hove albion": "brighton",
    "brighton hove albion": "brighton",
    "west ham united": "west ham",
    "afc bournemouth": "bournemouth",
    "luton town": "luton",
    "leeds united": "leeds",
    "leicester city": "leicester",
    "norwich city": "norwich",
    "cardiff city": "cardiff",
    "swansea city": "swansea",
    "huddersfield town": "huddersfield",
    "stoke city": "stoke",
    "west bromwich albion": "west brom",
    "queens park rangers": "qpr",
    "sheffield united": "sheffield utd",
    "sheffield wednesday": "sheffield weds",
    # Germany
    "bayern munchen": "bayern munich",
    "eintracht frankfurt": "ein frankfurt",
    "borussia monchengladbach": "mgladbach",
    "borussia dortmund": "dortmund",
    "1 fc koln": "fc koln",
    "hertha bsc": "hertha",
    "hertha berlin": "hertha",
    "arminia bielefeld": "bielefeld",
    "bayer 04 leverkusen": "leverkusen",
    "bayer leverkusen": "leverkusen",
    "vfb stuttgart": "stuttgart",
    "vfl wolfsburg": "wolfsburg",
    "mainz 05": "mainz",
    "1899 hoffenheim": "hoffenheim",
    "fc augsburg": "augsburg",
    "sc paderborn 07": "paderborn",
    "vfl bochum": "bochum",
    # Spain
    "athletic club": "ath bilbao",
    "athletic bilbao": "ath bilbao",
    "atletico madrid": "ath madrid",
    "atletico de madrid": "ath madrid",
    "real sociedad": "sociedad",
    "sporting gijon": "sp gijon",
    "real betis": "betis",
    "celta vigo": "celta",
    "real valladolid": "valladolid",
    "deportivo la coruna": "la coruna",
    "espanyol barcelona": "espanyol",
    # France
    "paris saint germain": "paris sg",
    "saint etienne": "st etienne",
    "olympique marseille": "marseille",
    "olympique lyonnais": "lyon",
    "as monaco": "monaco",
    "lille osc": "lille",
    "stade rennais": "rennes",
    "ogc nice": "nice",
    "rc lens": "lens",
    "stade de reims": "reims",
    "montpellier hsc": "montpellier",
    "rc strasbourg": "strasbourg",
    "fc nantes": "nantes",
    "stade brestois": "brest",
    "toulouse fc": "toulouse",
    "aj auxerre": "auxerre",
    "angers sco": "angers",
    "estac troyes": "troyes",
    "fc lorient": "lorient",
    "clermont foot": "clermont",
    "ac ajaccio": "ajaccio",
}


def _normalise(name: str) -> str:
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.replace("'", "").replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def _team_key(name: str) -> str:
    normalised = _normalise(name)
    return _ALIASES.get(normalised, normalised)


def _score(left: str, right: str) -> float:
    a, b = _team_key(left), _team_key(right)
    if a == b:
        return 100.0
    return max(fuzz.WRatio(a, b), fuzz.token_set_ratio(a, b))


def align_to_market(
    sb_matches: pd.DataFrame, market: pd.DataFrame
) -> pd.DataFrame:
    """Match StatsBomb fixtures to football-data rows by date and team names."""
    columns = ["match_id", "market_index", "alignment_score"]
    if sb_matches.empty or market.empty:
        return pd.DataFrame(columns=columns)
    frame = market.reset_index(drop=True).copy()
    frame["date"] = (
        pd.to_datetime(frame["date"], utc=True).dt.tz_localize(None).dt.normalize()
    )
    by_date: dict[pd.Timestamp, list[int]] = {}
    for index, date in frame["date"].items():
        for offset in (-1, 0, 1):
            by_date.setdefault(date + pd.Timedelta(days=offset), []).append(index)
    rows: list[dict[str, Any]] = []
    for match in sb_matches.itertuples(index=False):
        date = pd.Timestamp(match.date)
        if date.tzinfo is not None:
            date = date.tz_convert("UTC").tz_localize(None)
        date = date.normalize()
        candidates = by_date.get(date, [])
        best: tuple[float, int] | None = None
        for index in candidates:
            row = frame.iloc[index]
            score = min(
                _score(match.home_team, row["home_team"]),
                _score(match.away_team, row["away_team"]),
            )
            if best is None or score > best[0]:
                best = (score, index)
        if best is not None and best[0] >= 85.0:
            rows.append(
                {
                    "match_id": str(match.match_id),
                    "market_index": int(best[1]),
                    "alignment_score": float(best[0]),
                }
            )
    return pd.DataFrame(rows, columns=columns)


def _team_minutes(lineups: pd.DataFrame) -> dict[int, dict[str, dict[int, float]]]:
    """match_id -> {'home'/'away' team name': {player_id: minutes}} is not known
    here, so the caller supplies the side mapping. This helper groups by team.
    """
    table: dict[int, dict[str, dict[int, float]]] = {}
    for row in lineups.itertuples(index=False):
        table.setdefault(str(row.match_id), {}).setdefault(str(row.team), {})[
            int(row.player_id)
        ] = float(row.minutes)
    return table


@dataclass
class PlayerState:
    version: str
    index: dict[int, int]
    attack: np.ndarray
    defence: np.ndarray
    intercept: float
    home: float
    alpha: float
    train_matches: int
    train_rows: int


def _design_row(
    minutes: dict[int, float],
    opponent: dict[int, float],
    index: dict[int, int],
    home: int,
) -> tuple[np.ndarray, np.ndarray]:
    size = len(index)
    attack = np.zeros(size, dtype=float)
    defence = np.zeros(size, dtype=float)
    for player, value in minutes.items():
        position = index.get(player)
        if position is not None:
            attack[position] = value / 90.0
    for player, value in opponent.items():
        position = index.get(player)
        if position is not None:
            defence[position] = value / 90.0
    return np.concatenate([attack, defence, [float(home)]]), np.concatenate(
        [attack, defence, [0.0]]
    )


def expected_minutes(
    matches: pd.DataFrame,
    lineups: pd.DataFrame,
    window: int = 5,
) -> pd.DataFrame:
    """Pre-match expected minutes from each player's recent involvement.

    The actual lineup and substitution minutes are only known at kick-off, so a
    betting model must not use them. For every match this takes each player's
    mean minutes across that team's previous ``window`` matches, and zeroes any
    player listed as unavailable for the current match. Columns:
    ``match_id, team, player_id, expected_minutes``.
    """
    columns = ["match_id", "team", "player_id", "expected_minutes"]
    if matches.empty or lineups.empty:
        return pd.DataFrame(columns=columns)
    frame = matches[["match_id", "date", "home_team", "away_team"]].copy()
    frame["date"] = pd.to_datetime(frame["date"])
    team_matches: dict[str, list[tuple[pd.Timestamp, str]]] = {}
    for row in frame.sort_values("date").itertuples(index=False):
        for team in (row.home_team, row.away_team):
            team_matches.setdefault(str(team), []).append((row.date, str(row.match_id)))
    unavailable = {
        (str(row.match_id), str(row.team), int(row.player_id))
        for row in lineups.itertuples(index=False)
        if str(getattr(row, "role", "")) == "unavailable"
    }
    minutes = {
        (str(row.match_id), str(row.team), int(row.player_id)): float(row.minutes)
        for row in lineups.itertuples(index=False)
    }
    rows: list[dict[str, Any]] = []
    for team, history in team_matches.items():
        history.sort()
        match_ids = [match_id for _, match_id in history]
        players = sorted(
            {player for (match_id, team_name, player) in minutes if team_name == team}
        )
        if not players:
            continue
        values = np.zeros((len(players), len(match_ids)), dtype=float)
        position = {player: index for index, player in enumerate(players)}
        for column, match_id in enumerate(match_ids):
            for player in players:
                values[position[player], column] = minutes.get(
                    (match_id, team, player), 0.0
                )
        wide = pd.DataFrame(values, index=players, columns=match_ids)
        expected = (
            wide.T.shift(1).rolling(window, min_periods=1).mean().T.fillna(0.0)
        )
        for column, match_id in enumerate(match_ids):
            for player in players:
                key = (match_id, team, player)
                value = 0.0 if key in unavailable else float(expected.iloc[position[player], column])
                rows.append(
                    {
                        "match_id": match_id,
                        "team": team,
                        "player_id": player,
                        "expected_minutes": max(0.0, min(90.0, value)),
                    }
                )
    return pd.DataFrame(rows, columns=columns)


def _expected_lineups(
    matches: pd.DataFrame, lineups: pd.DataFrame, window: int = 5
) -> pd.DataFrame:
    expected = expected_minutes(matches, lineups, window=window)
    frame = lineups.assign(match_id=lineups["match_id"].astype(str)).drop(
        columns=["minutes"], errors="ignore"
    )
    expected["match_id"] = expected["match_id"].astype(str)
    frame = frame.merge(expected, on=["match_id", "team", "player_id"], how="left")
    frame["minutes"] = frame["expected_minutes"].fillna(0.0)
    return frame.drop(columns=["expected_minutes"])


def fit_player_state(
    matches: pd.DataFrame,
    lineups: pd.DataFrame,
    alpha: float = 5.0,
) -> PlayerState:
    """Fit a minutes-weighted player attack/defence Poisson model."""
    if matches.empty or lineups.empty:
        raise ValueError("no training data")
    players = sorted({int(p) for p in lineups["player_id"].unique()})
    index = {player: position for position, player in enumerate(players)}
    team_table = _team_minutes(lineups)
    side_by_match = {
        str(row.match_id): (str(row.home_team), str(row.away_team))
        for row in matches.itertuples(index=False)
    }
    rows: list[np.ndarray] = []
    targets: list[float] = []
    for match in matches.itertuples(index=False):
        match_id = str(match.match_id)
        teams = team_table.get(match_id)
        sides = side_by_match.get(match_id)
        if not teams or not sides:
            continue
        home_team, away_team = sides
        home_minutes = teams.get(home_team)
        away_minutes = teams.get(away_team)
        if not home_minutes or not away_minutes:
            continue
        rows.append(_design_row(home_minutes, away_minutes, index, 1)[0])
        rows.append(_design_row(away_minutes, home_minutes, index, 0)[0])
        targets.extend([float(match.home_goals), float(match.away_goals)])
    if not rows:
        raise ValueError("no usable matches")
    design = np.vstack(rows)
    model = PoissonRegressor(alpha=alpha, max_iter=3000).fit(
        design, np.asarray(targets, dtype=float)
    )
    coefficients = np.asarray(model.coef_, dtype=float)
    size = len(index)
    return PlayerState(
        version="football-player-v1.0",
        index=index,
        attack=coefficients[:size],
        defence=coefficients[size : 2 * size],
        intercept=float(model.intercept_),
        home=float(coefficients[-1]),
        alpha=alpha,
        train_matches=len(rows) // 2,
        train_rows=len(rows),
    )


def predict_match(
    state: PlayerState,
    home_minutes: dict[int, float],
    away_minutes: dict[int, float],
) -> tuple[float, float]:
    home_attack = sum(
        state.attack[state.index[p]] * m / 90.0
        for p, m in home_minutes.items()
        if p in state.index
    )
    away_attack = sum(
        state.attack[state.index[p]] * m / 90.0
        for p, m in away_minutes.items()
        if p in state.index
    )
    home_defence = sum(
        state.defence[state.index[p]] * m / 90.0
        for p, m in home_minutes.items()
        if p in state.index
    )
    away_defence = sum(
        state.defence[state.index[p]] * m / 90.0
        for p, m in away_minutes.items()
        if p in state.index
    )
    lam_home = math.exp(
        state.intercept + state.home + home_attack + away_defence
    )
    lam_away = math.exp(state.intercept + away_attack + home_defence)
    return min(max(lam_home, 0.05), 8.0), min(max(lam_away, 0.05), 8.0)


MARKET_DIVISIONS = {
    "epl": "E0",
    "laliga": "SP1",
    "bundesliga": "D1",
    "seriea": "I1",
    "ligue1": "F1",
}


def load_market_frame(ctx: Any, league: str = "laliga") -> pd.DataFrame:
    """football-data rows for one league with Pinnacle pre and closing 1X2."""
    from pathlib import Path

    division = MARKET_DIVISIONS.get(league)
    if division is None:
        raise ValueError(f"unknown league {league!r}")
    rows: list[pd.DataFrame] = []
    for path in sorted((ctx.raw_dir / "football").glob(f"{league}_*.csv")):
        code = Path(path).stem.split("_")[-1]
        if not code.isdigit():
            continue
        start = int(code[:2]) + (2000 if int(code[:2]) < 70 else 1900)
        season = f"{start}-{str(start + 1)[-2:]}"
        try:
            raw = pd.read_csv(path, encoding="utf-8-sig")
        except Exception:  # noqa: BLE001
            continue
        if not {"Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(raw.columns):
            continue
        frame = pd.DataFrame(
            {
                "season": season,
                "date": pd.to_datetime(
                    raw["Date"], dayfirst=True, errors="coerce", format="mixed"
                ),
                "home_team": raw["HomeTeam"].astype(str).str.strip(),
                "away_team": raw["AwayTeam"].astype(str).str.strip(),
                "home_goals": pd.to_numeric(raw["FTHG"], errors="coerce"),
                "away_goals": pd.to_numeric(raw["FTAG"], errors="coerce"),
                "ps_home": pd.to_numeric(raw.get("PSH"), errors="coerce"),
                "ps_draw": pd.to_numeric(raw.get("PSD"), errors="coerce"),
                "ps_away": pd.to_numeric(raw.get("PSA"), errors="coerce"),
                "psc_home": pd.to_numeric(raw.get("PSCH"), errors="coerce"),
                "psc_draw": pd.to_numeric(raw.get("PSCD"), errors="coerce"),
                "psc_away": pd.to_numeric(raw.get("PSCA"), errors="coerce"),
            }
        )
        frame = frame.dropna(subset=["date", "home_goals", "away_goals"])
        frame["match_id"] = (
            frame["season"]
            + f":{division}:"
            + frame["date"].dt.strftime("%Y-%m-%d")
            + ":"
            + frame["home_team"]
            + ":"
            + frame["away_team"]
        )
        rows.append(frame)
    if not rows:
        return pd.DataFrame()
    return pd.concat(rows, ignore_index=True)


def load_laliga_market(ctx: Any) -> pd.DataFrame:
    return load_market_frame(ctx, "laliga")


def one_x_two(lam_home: float, lam_away: float, rho: float = 0.0) -> tuple[float, float, float]:
    matrix = score_matrix(lam_home, lam_away, rho)
    home = float(np.tril(matrix, -1).sum())
    draw = float(np.trace(matrix))
    away = float(np.triu(matrix, 1).sum())
    total = home + draw + away
    if total <= 0:
        return 1.0 / 3, 1.0 / 3, 1.0 / 3
    return home / total, draw / total, away / total


def walk_forward_player(
    sb_matches: pd.DataFrame,
    lineups: pd.DataFrame,
    *,
    train_through: str = "2015/16",
    test_from: str | None = None,
    alpha: float = 5.0,
    use_expected: bool = True,
) -> pd.DataFrame:
    """Fit on prior matches and predict the rest.

    Without ``test_from`` the split is seasonal (train on everything up to and
    including ``train_through``, predict later seasons). With ``test_from`` it
    is a date split, which is the only way to test within the one complete
    season StatsBomb publishes.
    """
    team_table = _team_minutes(lineups)
    if test_from is not None:
        cutoff = pd.Timestamp(test_from)
        train = sb_matches[sb_matches["date"] < cutoff]
        test_ids = {
            str(value)
            for value in sb_matches[sb_matches["date"] >= cutoff]["match_id"]
        }
    else:
        train = sb_matches[sb_matches["season"] <= train_through]
        test_ids = {
            str(value)
            for value in sb_matches[sb_matches["season"] > train_through]["match_id"]
        }
    if use_expected:
        lineups = _expected_lineups(sb_matches, lineups)
    state = fit_player_state(train, lineups, alpha=alpha)
    rows: list[dict[str, Any]] = []
    for match in sb_matches.itertuples(index=False):
        match_id = str(match.match_id)
        if match_id not in test_ids:
            continue
        teams = team_table.get(match_id)
        if not teams:
            continue
        home_minutes = teams.get(str(match.home_team))
        away_minutes = teams.get(str(match.away_team))
        if not home_minutes or not away_minutes:
            continue
        lam_home, lam_away = predict_match(state, home_minutes, away_minutes)
        p_home, p_draw, p_away = one_x_two(lam_home, lam_away)
        rows.append(
            {
                "match_id": match_id,
                "date": pd.Timestamp(match.date),
                "home_team": str(match.home_team),
                "away_team": str(match.away_team),
                "p_home": p_home,
                "p_draw": p_draw,
                "p_away": p_away,
                "lam_home": lam_home,
                "lam_away": lam_away,
                "season": str(match.season),
            }
        )
    return pd.DataFrame(rows)


def score_predictions(probs: pd.DataFrame, aligned: pd.DataFrame, market: pd.DataFrame) -> dict[str, Any]:
    """Log loss and a conditional-information test against the market close."""
    if probs.empty or aligned.empty:
        return {"n": 0}
    market = market.reset_index(drop=True)
    probs = probs.assign(match_id=probs["match_id"].astype(str))
    aligned = aligned.assign(match_id=aligned["match_id"].astype(str))
    frame = probs.merge(aligned[["match_id", "market_index"]], on="match_id")
    frame["row"] = frame["market_index"].map(lambda i: int(i))
    rows: list[dict[str, Any]] = []
    for row in frame.itertuples(index=False):
        source = market.iloc[int(row.market_index)]
        home_goals = pd.to_numeric(source.get("home_goals"), errors="coerce")
        away_goals = pd.to_numeric(source.get("away_goals"), errors="coerce")
        if not (pd.notna(home_goals) and pd.notna(away_goals)):
            continue
        if home_goals > away_goals:
            outcome = 0
        elif home_goals < away_goals:
            outcome = 2
        else:
            outcome = 1
        model = np.array([row.p_home, row.p_draw, row.p_away])
        close = np.array(
            [
                pd.to_numeric(source.get("psc_home"), errors="coerce"),
                pd.to_numeric(source.get("psc_draw"), errors="coerce"),
                pd.to_numeric(source.get("psc_away"), errors="coerce"),
            ]
        )
        if np.any(~np.isfinite(close)) or np.any(close <= 1.0):
            continue
        fair = 1.0 / close
        fair = fair / fair.sum()
        one_hot = np.zeros(3)
        one_hot[outcome] = 1.0
        rows.append(
            {
                "outcome": outcome,
                "model": model,
                "fair": fair,
                "model_ll": -math.log(max(1e-9, model[outcome])),
                "market_ll": -math.log(max(1e-9, fair[outcome])),
                "model_brier": float(np.sum((model - one_hot) ** 2)),
                "market_brier": float(np.sum((fair - one_hot) ** 2)),
                "p_home": model[0],
                "m_home": fair[0],
                "won_home": int(outcome == 0),
            }
        )
    if not rows:
        return {"n": 0}
    frame = pd.DataFrame(rows)
    home = frame[["p_home", "m_home", "won_home"]].copy()
    logit = lambda v: np.log(np.clip(v, 1e-6, 1 - 1e-6) / (1 - np.clip(v, 1e-6, 1 - 1e-6)))
    coefficient = None
    if home["won_home"].nunique() > 1:
        from sklearn.linear_model import LogisticRegression

        features = np.column_stack(
            [logit(home["m_home"].to_numpy()), logit(home["p_home"].to_numpy())]
        )
        model = LogisticRegression(C=1e6, max_iter=2000).fit(
            features, home["won_home"].to_numpy()
        )
        coefficient = float(model.coef_[0][1])
    return {
        "n": int(len(frame)),
        "model_log_loss": float(frame["model_ll"].mean()),
        "market_log_loss": float(frame["market_ll"].mean()),
        "model_brier": float(frame["model_brier"].mean()),
        "market_brier": float(frame["market_brier"].mean()),
        "model_coefficient": coefficient,
        "market_coefficient": float(model.coef_[0][0]) if coefficient is not None else None,
    }
