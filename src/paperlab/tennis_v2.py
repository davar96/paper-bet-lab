from __future__ import annotations

import json
import math
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from sklearn.preprocessing import StandardScaler

from .config import AppContext
from .data import download_sackmann, load_matches
from .elo import sigmoid
from .model import EloState
from .names import normalize_name
from .resolver import NameResolver
from .tennisdata import download_tennisdata, load_tennisdata

VERSION = "tennis-v2.0"
FEATURES = [
    "elo_diff",
    "surface_elo_diff",
    "rank_score_diff",
    "winrate10_diff",
    "rest_diff",
    "ace_rate_diff",
    "df_rate_diff",
    "first_serve_won_diff",
    "bp_saved_diff",
    "age_diff",
    "height_diff",
]


def _safe(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _rate(numerator: Any, denominator: Any, default: float) -> float:
    top = _safe(numerator, 0.0)
    bottom = _safe(denominator, 0.0)
    return top / bottom if bottom > 0 else default


def _player_stats(player: str, players: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return players.get(
        player,
        {
            "recent": [],
            "last_date": None,
            "aces": 0.0,
            "df": 0.0,
            "svpt": 0.0,
            "first_in": 0.0,
            "first_won": 0.0,
            "bp_saved": 0.0,
            "bp_faced": 0.0,
            "matches": 0,
        },
    )


def _rest_days(last_date: str | None, current: pd.Timestamp) -> float:
    if not last_date:
        return 7.0
    try:
        parsed = pd.Timestamp(last_date)
    except ValueError:
        return 7.0
    return float(min(14.0, max(0.0, (current - parsed).days)))


def _feature_values(
    winner: str,
    loser: str,
    date: pd.Timestamp,
    state: EloState,
    players: dict[str, dict[str, Any]],
    winner_rank: Any,
    loser_rank: Any,
    winner_age: Any,
    loser_age: Any,
    winner_ht: Any,
    loser_ht: Any,
) -> dict[str, float]:
    win = _player_stats(winner, players)
    los = _player_stats(loser, players)
    win_recent = sum(win["recent"]) / len(win["recent"]) if win["recent"] else 0.5
    los_recent = sum(los["recent"]) / len(los["recent"]) if los["recent"] else 0.5
    win_rank = _safe(winner_rank, 500.0)
    los_rank = _safe(loser_rank, 500.0)
    win_rank = max(1.0, win_rank)
    los_rank = max(1.0, los_rank)
    return {
        "elo_diff": state.rating(winner) - state.rating(loser),
        "surface_elo_diff": state.surface_rating(winner, str(date.year)) - state.surface_rating(loser, str(date.year)),
        "rank_score_diff": -math.log(win_rank) + math.log(los_rank),
        "winrate10_diff": win_recent - los_recent,
        "rest_diff": _rest_days(win["last_date"], date) - _rest_days(los["last_date"], date),
        "ace_rate_diff": _rate(win["aces"], win["svpt"], 0.05) - _rate(los["aces"], los["svpt"], 0.05),
        "df_rate_diff": _rate(win["df"], win["svpt"], 0.05) - _rate(los["df"], los["svpt"], 0.05),
        "first_serve_won_diff": _rate(win["first_won"], win["first_in"], 0.65) - _rate(los["first_won"], los["first_in"], 0.65),
        "bp_saved_diff": _rate(win["bp_saved"], win["bp_faced"], 0.60) - _rate(los["bp_saved"], los["bp_faced"], 0.60),
        "age_diff": _safe(winner_age, 25.0) - _safe(loser_age, 25.0),
        "height_diff": _safe(winner_ht, 180.0) - _safe(loser_ht, 180.0),
    }


def _update_player(
    player: str,
    won: bool,
    date: pd.Timestamp,
    players: dict[str, dict[str, Any]],
    *,
    aces: Any = 0,
    df: Any = 0,
    svpt: Any = 0,
    first_in: Any = 0,
    first_won: Any = 0,
    bp_saved: Any = 0,
    bp_faced: Any = 0,
    rank: Any = None,
    age: Any = None,
    height: Any = None,
) -> None:
    data = players.setdefault(
        player,
        {
            "recent": [],
            "last_date": None,
            "aces": 0.0,
            "df": 0.0,
            "svpt": 0.0,
            "first_in": 0.0,
            "first_won": 0.0,
            "bp_saved": 0.0,
            "bp_faced": 0.0,
            "matches": 0,
            "rank": None,
            "age": None,
            "height": None,
        },
    )
    data["recent"].append(1 if won else 0)
    data["recent"] = data["recent"][-10:]
    data["last_date"] = date.date().isoformat()
    data["aces"] += _safe(aces, 0)
    data["df"] += _safe(df, 0)
    data["svpt"] += _safe(svpt, 0)
    data["first_in"] += _safe(first_in, 0)
    data["first_won"] += _safe(first_won, 0)
    data["bp_saved"] += _safe(bp_saved, 0)
    data["bp_faced"] += _safe(bp_faced, 0)
    data["matches"] += 1
    if rank is not None:
        data["rank"] = _safe(rank, 500.0)
    if age is not None:
        data["age"] = _safe(age, 25.0)
    if height is not None:
        data["height"] = _safe(height, 180.0)


def build_training_rows(matches: pd.DataFrame) -> tuple[pd.DataFrame, EloState, dict[str, dict[str, Any]]]:
    state = EloState(k_factor=32.0)
    players: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    for row in matches.sort_values(["date", "tourney_id", "match_num"]).itertuples(index=False):
        surface = str(row.surface)
        date = pd.Timestamp(row.date)
        values = _feature_values(
            str(row.winner_name),
            str(row.loser_name),
            date,
            state,
            players,
            row.winner_rank if hasattr(row, "winner_rank") else None,
            row.loser_rank if hasattr(row, "loser_rank") else None,
            row.winner_age if hasattr(row, "winner_age") else None,
            row.loser_age if hasattr(row, "loser_age") else None,
            row.winner_ht if hasattr(row, "winner_ht") else None,
            row.loser_ht if hasattr(row, "loser_ht") else None,
        )
        # The surface rating is stored under the actual surface, not the year.
        values["surface_elo_diff"] = state.surface_rating(str(row.winner_name), surface) - state.surface_rating(
            str(row.loser_name), surface
        )
        base = {
            "match_key": int(row.match_key),
            "date": date,
            "tour": row.tour,
            "tourney": row.tourney_name,
            "surface": surface,
            "winner_name": str(row.winner_name),
            "loser_name": str(row.loser_name),
            "odds_w": getattr(row, "odds_w", np.nan),
            "odds_l": getattr(row, "odds_l", np.nan),
        }
        rows.append({**base, **values, "target": 1})
        rows.append(
            {
                **base,
                **{name: -value for name, value in values.items()},
                "target": 0,
            }
        )
        state.update(str(row.winner_name), str(row.loser_name), surface)
        _update_player(
            str(row.winner_name),
            True,
            date,
            players,
            aces=getattr(row, "w_ace", 0),
            df=getattr(row, "w_df", 0),
            svpt=getattr(row, "w_svpt", 0),
            first_in=getattr(row, "w_1stIn", 0),
            first_won=getattr(row, "w_1stWon", 0),
            bp_saved=getattr(row, "w_bpSaved", 0),
            bp_faced=getattr(row, "w_bpFaced", 0),
            rank=getattr(row, "winner_rank", None),
            age=getattr(row, "winner_age", None),
            height=getattr(row, "winner_ht", None),
        )
        _update_player(
            str(row.loser_name),
            False,
            date,
            players,
            aces=getattr(row, "l_ace", 0),
            df=getattr(row, "l_df", 0),
            svpt=getattr(row, "l_svpt", 0),
            first_in=getattr(row, "l_1stIn", 0),
            first_won=getattr(row, "l_1stWon", 0),
            bp_saved=getattr(row, "l_bpSaved", 0),
            bp_faced=getattr(row, "l_bpFaced", 0),
            rank=getattr(row, "loser_rank", None),
            age=getattr(row, "loser_age", None),
            height=getattr(row, "loser_ht", None),
        )
    return pd.DataFrame(rows), state, players


def _metrics(frame: pd.DataFrame, probability: np.ndarray, label: str) -> dict[str, Any]:
    target = frame["target"].to_numpy(dtype=float)
    result = {
        "n": int(len(frame)),
        "brier": float(brier_score_loss(target, probability)),
        "log_loss": float(log_loss(target, probability, labels=[0, 1])),
    }
    winners = frame["target"].to_numpy(dtype=int) == 1
    result["accuracy"] = float(
        accuracy_score(
            frame.loc[winners, "target"].to_numpy(dtype=int),
            (probability[winners] >= 0.5).astype(int),
        )
    )
    return {f"{label}_{key}" if key != "n" else key: value for key, value in result.items()}


def _market_metrics(frame: pd.DataFrame, probability: np.ndarray) -> dict[str, Any] | None:
    subset = frame[
        (frame["target"] == 1)
        & frame["odds_w"].notna()
        & frame["odds_l"].notna()
        & (frame["odds_w"] > 1)
        & (frame["odds_l"] > 1)
    ].copy()
    if subset.empty:
        return None
    positions = subset.index.to_numpy()
    # frame row order is winner/loser; subset index maps into probability array.
    idx = np.array([frame.index.get_loc(index) for index in positions])
    implied_w = 1.0 / subset["odds_w"].astype(float)
    implied_l = 1.0 / subset["odds_l"].astype(float)
    market = (implied_w / (implied_w + implied_l)).to_numpy()
    outcomes = subset["target"].to_numpy(dtype=float)
    model = probability[idx]
    return {
        "n": int(len(subset)),
        "model_brier": float(brier_score_loss(outcomes, model)),
        "market_brier": float(brier_score_loss(outcomes, market)),
        "model_log_loss": float(log_loss(outcomes, model, labels=[0, 1])),
        "market_log_loss": float(log_loss(outcomes, market, labels=[0, 1])),
        "model_accuracy": float(accuracy_score(outcomes, model >= 0.5)),
        "market_accuracy": float(accuracy_score(outcomes, market >= 0.5)),
    }


def _market_roi(frame: pd.DataFrame, probability: np.ndarray) -> dict[str, Any] | None:
    """ROI of the model's best value pick per match against real book prices.

    Prices are decimal odds from a bookmaker, not Kalshi contracts, so a unit
    stake is sized at the quoted price and the only cost is that price. No
    exchange fee is applied.
    """
    if "match_key" not in frame.columns:
        return None
    index_positions = {index: position for position, index in enumerate(frame.index)}
    picks = []
    for _, group in frame.groupby("match_key"):
        if len(group) != 2:
            continue
        positions = [index_positions[index] for index in group.index]
        odds_w = group["odds_w"].dropna()
        odds_l = group["odds_l"].dropna()
        if odds_w.empty or odds_l.empty:
            continue
        winner_odds = float(odds_w.iloc[0])
        loser_odds = float(odds_l.iloc[0])
        if winner_odds <= 1 or loser_odds <= 1:
            continue
        implied_w = 1.0 / winner_odds
        implied_l = 1.0 / loser_odds
        market_w = implied_w / (implied_w + implied_l)
        market_l = 1.0 - market_w
        rows = group.to_dict("records")
        winner_row = next(item for item in rows if item["target"] == 1)
        loser_row = next(item for item in rows if item["target"] == 0)
        model_w = float(probability[index_positions[group.index[rows.index(winner_row)]]])
        model_l = float(probability[index_positions[group.index[rows.index(loser_row)]]])
        edges = [(model_w - market_w, winner_row, winner_odds, 1), (model_l - market_l, loser_row, loser_odds, 0)]
        edge, row, entry_odds, won_value = max(edges, key=lambda item: item[0])
        entry_prob = 1.0 / entry_odds
        model_prob = probability[index_positions[group.index[rows.index(row)]]]
        ev = model_prob * (entry_odds - 1.0) - (1.0 - model_prob)
        if edge >= 0.05 and ev >= 0.03 and 0.10 <= entry_prob <= 0.90:
            won = bool(won_value)
            picks.append((entry_odds - 1.0) if won else -1.0)
    if not picks:
        return {"picks": 0, "roi": None}
    return {
        "picks": len(picks),
        "roi": float(sum(picks) / len(picks)),
        "wins": int(sum(1 for value in picks if value > 0)),
    }


def _load_all_matches(ctx: AppContext) -> pd.DataFrame:
    download_sackmann(ctx)
    sackmann = load_matches(ctx)
    years = ctx.config.data.tennisdata_years
    if years:
        cutoff = pd.Timestamp(f"{min(years)}-01-01")
        sackmann = sackmann[sackmann["date"] < cutoff].copy()
        download_tennisdata(ctx)
        canonical = set(sackmann["winner_name"]) | set(sackmann["loser_name"])
        recent = load_tennisdata(ctx, canonical)
        if not recent.empty:
            sackmann = pd.concat([sackmann, recent], ignore_index=True)
    matches = sackmann.sort_values(["date", "tourney_id", "match_num"]).reset_index(drop=True)
    matches["match_key"] = matches.index
    for column in ("odds_w", "odds_l"):
        if column not in matches.columns:
            matches[column] = np.nan
    return matches


def build_tennis_v2_model(
    ctx: AppContext,
    force: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    matches = _load_all_matches(ctx)
    training, state, players = build_training_rows(matches)
    training["date"] = pd.to_datetime(training["date"])
    train = training[
        (training["date"] >= pd.Timestamp(ctx.config.model.calibration_train_start))
        & (training["date"] <= pd.Timestamp(ctx.config.model.calibration_train_end))
    ]
    test = training[
        (training["date"] >= pd.Timestamp(ctx.config.model.calibration_test_start))
        & (training["date"] <= pd.Timestamp(ctx.config.model.calibration_test_end))
    ]
    if train.empty or test.empty:
        raise RuntimeError("Tennis-v2 calibration window produced no rows.")
    scaler = StandardScaler()
    x_train = scaler.fit_transform(train[FEATURES].to_numpy(dtype=float))
    model = LogisticRegression(C=0.5, max_iter=3000)
    model.fit(x_train, train["target"].to_numpy(dtype=int))
    train_probability = model.predict_proba(x_train)[:, 1]
    x_test = scaler.transform(test[FEATURES].to_numpy(dtype=float))
    test_probability = model.predict_proba(x_test)[:, 1]
    payload = {
        "version": VERSION,
        "features": FEATURES,
        "coefficients": [float(value) for value in model.coef_[0]],
        "intercept": float(model.intercept_[0]),
        "mean": [float(value) for value in scaler.mean_],
        "scale": [float(value) for value in scaler.scale_],
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "state": state.to_dict(),
        "players": players,
        "train": _metrics(train, train_probability, "model"),
        "test": _metrics(test, test_probability, "model"),
        "market_test": _market_metrics(test, test_probability),
        "market_roi": _market_roi(test, test_probability),
    }
    target_dir = ctx.sport_model_dir("tennis_v2")
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / "model.json"
    if freeze_calibration and path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        existing["state"] = payload["state"]
        existing["players"] = payload["players"]
        existing["state_refreshed_at"] = payload["trained_at"]
        payload = existing
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (target_dir / "backtest.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    market = payload.get("market_test") or {}
    print(
        f"tennis-v2 matches={len(matches)} players={len(players)} "
        f"test_brier={payload['test']['model_brier']:.4f} "
        f"test_accuracy={payload['test']['model_accuracy']:.3f} "
        f"market_n={market.get('n', 0)} "
        f"model_market_brier={market.get('model_brier')} "
        f"market_brier={market.get('market_brier')}"
    )
    return payload


class TennisV2Model:
    version = VERSION

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.state = EloState.from_dict(payload["state"])
        self.players = payload.get("players") or {}
        self.features = payload["features"]
        self.coefficients = np.array(payload["coefficients"], dtype=float)
        self.intercept = float(payload["intercept"])
        self.mean = np.array(payload["mean"], dtype=float)
        self.scale = np.array(payload["scale"], dtype=float)
        self.resolver = NameResolver(
            set(self.state.overall), threshold=88, team_aliases=False
        )

    @classmethod
    def load(cls, ctx: AppContext) -> "TennisV2Model | None":
        path = ctx.sport_model_dir("tennis_v2") / "model.json"
        if not path.exists():
            return None
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def resolve(self, name: str) -> str | None:
        return self.resolver.resolve(name)

    def _features(
        self, player_a: str, player_b: str, surface: str | None = None
    ) -> dict[str, float]:
        now = pd.Timestamp.now(tz="UTC").tz_localize(None)
        a = _player_stats(player_a, self.players)
        b = _player_stats(player_b, self.players)
        rank_a = _safe(a.get("rank"), 500.0)
        rank_b = _safe(b.get("rank"), 500.0)
        return {
            "elo_diff": self.state.rating(player_a) - self.state.rating(player_b),
            "surface_elo_diff": (
                self.state.surface_rating(player_a, surface)
                - self.state.surface_rating(player_b, surface)
                if surface
                else 0.0
            ),
            "rank_score_diff": -math.log(max(1.0, rank_a)) + math.log(max(1.0, rank_b)),
            "winrate10_diff": (sum(a["recent"]) / len(a["recent"]) if a["recent"] else 0.5)
            - (sum(b["recent"]) / len(b["recent"]) if b["recent"] else 0.5),
            "rest_diff": _rest_days(a["last_date"], now) - _rest_days(b["last_date"], now),
            "ace_rate_diff": _rate(a["aces"], a["svpt"], 0.05)
            - _rate(b["aces"], b["svpt"], 0.05),
            "df_rate_diff": _rate(a["df"], a["svpt"], 0.05)
            - _rate(b["df"], b["svpt"], 0.05),
            "first_serve_won_diff": _rate(a["first_won"], a["first_in"], 0.65)
            - _rate(b["first_won"], b["first_in"], 0.65),
            "bp_saved_diff": _rate(a["bp_saved"], a["bp_faced"], 0.60)
            - _rate(b["bp_saved"], b["bp_faced"], 0.60),
            "age_diff": _safe(a.get("age"), 25.0) - _safe(b.get("age"), 25.0),
            "height_diff": _safe(a.get("height"), 180.0) - _safe(b.get("height"), 180.0),
        }

    def predict(
        self, player_a: str, player_b: str, surface: str | None = None
    ) -> tuple[float, float] | None:
        resolved_a = self.resolve(player_a)
        resolved_b = self.resolve(player_b)
        if not resolved_a or not resolved_b or resolved_a == resolved_b:
            return None
        if self.state.match_count(resolved_a) < 5 or self.state.match_count(resolved_b) < 5:
            return None
        values = self._features(resolved_a, resolved_b, surface)
        x = np.array([values[name] for name in self.features], dtype=float)
        x = (x - self.mean) / np.where(self.scale == 0, 1.0, self.scale)
        probability = sigmoid(float(self.intercept + np.dot(self.coefficients, x)))
        return probability, 1.0 - probability
