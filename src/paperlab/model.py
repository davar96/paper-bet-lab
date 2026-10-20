from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from rapidfuzz import process as fuzz_process
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss

from .config import AppContext
from .data import download_sackmann, load_matches, save_training
from .names import normalize_name
from .tennisdata import download_tennisdata, load_tennisdata


DEFAULT_RATING = 1500.0


def expected_score(rating_a: float, rating_b: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))


def sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


@dataclass
class EloState:
    k_factor: float = 32.0
    overall: dict[str, float] = field(default_factory=dict)
    surface: dict[str, dict[str, float]] = field(default_factory=dict)
    matches: dict[str, int] = field(default_factory=dict)

    def rating(self, player: str) -> float:
        return float(self.overall.get(player, DEFAULT_RATING))

    def surface_rating(self, player: str, surface: str | None) -> float:
        if not surface:
            return self.rating(player)
        return float(self.surface.get(surface, {}).get(player, DEFAULT_RATING))

    def match_count(self, player: str) -> int:
        return int(self.matches.get(player, 0))

    def update(self, winner: str, loser: str, surface: str | None) -> None:
        winner_rating = self.rating(winner)
        loser_rating = self.rating(loser)
        expected = expected_score(winner_rating, loser_rating)
        delta = self.k_factor * (1.0 - expected)
        self.overall[winner] = winner_rating + delta
        self.overall[loser] = loser_rating - delta
        self.matches[winner] = self.match_count(winner) + 1
        self.matches[loser] = self.match_count(loser) + 1

        if surface:
            surface_ratings = self.surface.setdefault(surface, {})
            winner_surface = float(surface_ratings.get(winner, DEFAULT_RATING))
            loser_surface = float(surface_ratings.get(loser, DEFAULT_RATING))
            surface_expected = expected_score(winner_surface, loser_surface)
            surface_delta = self.k_factor * (1.0 - surface_expected)
            surface_ratings[winner] = winner_surface + surface_delta
            surface_ratings[loser] = loser_surface - surface_delta

    def to_dict(self) -> dict[str, Any]:
        return {
            "k_factor": self.k_factor,
            "overall": {key: float(value) for key, value in self.overall.items()},
            "surface": {
                surface: {
                    key: float(value) for key, value in ratings.items()
                }
                for surface, ratings in self.surface.items()
            },
            "matches": {key: int(value) for key, value in self.matches.items()},
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "EloState":
        return cls(
            k_factor=float(payload.get("k_factor", 32.0)),
            overall={
                key: float(value)
                for key, value in (payload.get("overall") or {}).items()
            },
            surface={
                surface: {
                    key: float(value) for key, value in ratings.items()
                }
                for surface, ratings in (payload.get("surface") or {}).items()
            },
            matches={
                key: int(value)
                for key, value in (payload.get("matches") or {}).items()
            },
        )


def build_training_rows(
    matches: pd.DataFrame,
    k_factor: float,
) -> tuple[pd.DataFrame, EloState]:
    state = EloState(k_factor=k_factor)
    rows: list[dict[str, Any]] = []

    for row in matches.itertuples(index=False):
        winner = str(row.winner_name)
        loser = str(row.loser_name)
        surface = str(row.surface)
        winner_rating = state.rating(winner)
        loser_rating = state.rating(loser)
        diff = winner_rating - loser_rating
        surface_diff = state.surface_rating(winner, surface) - state.surface_rating(
            loser, surface
        )
        base = {
            "match_key": int(row.match_key),
            "date": row.date,
            "tour": row.tour,
            "tourney": row.tourney_name,
            "surface": surface,
            "round": row.round,
            "best_of": row.best_of,
            "winner_name": winner,
            "loser_name": loser,
            "winner_rank": row.winner_rank,
            "loser_rank": row.loser_rank,
            "odds_w": getattr(row, "odds_w", None),
            "odds_l": getattr(row, "odds_l", None),
            "elo_diff": diff,
            "surface_elo_diff": surface_diff,
        }
        rows.append({**base, "target": 1, "orientation": "winner"})
        rows.append(
            {
                **base,
                "elo_diff": -diff,
                "surface_elo_diff": -surface_diff,
                "target": 0,
                "orientation": "loser",
            }
        )
        state.update(winner, loser, surface)

    return pd.DataFrame(rows), state


def save_state(state: EloState, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.to_dict(), indent=2), encoding="utf-8")


def load_state(path: Path) -> EloState:
    return EloState.from_dict(json.loads(path.read_text(encoding="utf-8")))


def _evaluate(
    frame: pd.DataFrame,
    coefficient: float,
    intercept: float,
) -> dict[str, Any]:
    if frame.empty:
        return {"n": 0}
    diff = frame["elo_diff"].to_numpy(dtype=float)
    target = frame["target"].to_numpy(dtype=float)
    probability = np.array(
        [sigmoid(coefficient * value + intercept) for value in diff],
        dtype=float,
    )
    winner_mask = frame["orientation"].to_numpy() == "winner"
    baseline = np.array(
        [sigmoid(value / 400.0) for value in diff],
        dtype=float,
    )
    return {
        "n": int(len(frame)),
        "matches": int(winner_mask.sum()),
        "brier": float(brier_score_loss(target, probability)),
        "log_loss": float(log_loss(target, probability, labels=[0, 1])),
        "accuracy": float(
            accuracy_score(
                frame.loc[winner_mask, "target"].to_numpy(dtype=int),
                (probability[winner_mask] >= 0.5).astype(int),
            )
        ),
        "baseline_brier": float(brier_score_loss(target, baseline)),
        "baseline_log_loss": float(log_loss(target, baseline, labels=[0, 1])),
        "baseline_accuracy": float(
            accuracy_score(
                frame.loc[winner_mask, "target"].to_numpy(dtype=int),
                (baseline[winner_mask] >= 0.5).astype(int),
            )
        ),
    }


def _market_metrics(
    frame: pd.DataFrame,
    coefficient: float,
    intercept: float,
) -> dict[str, Any] | None:
    if frame.empty or "odds_w" not in frame.columns:
        return None
    subset = frame[
        (frame["orientation"] == "winner")
        & frame["odds_w"].notna()
        & frame["odds_l"].notna()
        & (frame["odds_w"] > 1.0)
        & (frame["odds_l"] > 1.0)
    ].copy()
    if subset.empty:
        return None
    implied_w = 1.0 / subset["odds_w"].astype(float)
    implied_l = 1.0 / subset["odds_l"].astype(float)
    market = implied_w / (implied_w + implied_l)
    model = np.array(
        [
            sigmoid(coefficient * value + intercept)
            for value in subset["elo_diff"].to_numpy(dtype=float)
        ],
        dtype=float,
    )
    outcomes = subset["target"].to_numpy(dtype=float)
    return {
        "n": int(len(subset)),
        "model_brier": float(brier_score_loss(outcomes, model)),
        "market_brier": float(brier_score_loss(outcomes, market)),
        "model_log_loss": float(log_loss(outcomes, model, labels=[0, 1])),
        "market_log_loss": float(log_loss(outcomes, market, labels=[0, 1])),
        "model_accuracy": float(accuracy_score(outcomes, model >= 0.5)),
        "market_accuracy": float(accuracy_score(outcomes, market >= 0.5)),
    }


def train_calibration(
    training: pd.DataFrame,
    ctx: AppContext,
) -> dict[str, Any]:
    frame = training.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    train_start = pd.Timestamp(ctx.config.model.calibration_train_start)
    train_end = pd.Timestamp(ctx.config.model.calibration_train_end)
    test_start = pd.Timestamp(ctx.config.model.calibration_test_start)
    test_end = pd.Timestamp(ctx.config.model.calibration_test_end)

    train = frame[(frame["date"] >= train_start) & (frame["date"] <= train_end)]
    test = frame[(frame["date"] >= test_start) & (frame["date"] <= test_end)]
    if train.empty:
        raise RuntimeError("Calibration training window produced no rows.")
    if test.empty:
        raise RuntimeError("Calibration test window produced no rows.")

    model = LogisticRegression(C=1.0, max_iter=2000, solver="lbfgs")
    model.fit(train[["elo_diff"]].to_numpy(dtype=float), train["target"].to_numpy())
    coefficient = float(model.coef_[0][0])
    intercept = float(model.intercept_[0])

    payload = {
        "version": ctx.config.model.version,
        "coefficient": coefficient,
        "intercept": intercept,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train": _evaluate(train, coefficient, intercept),
        "test": _evaluate(test, coefficient, intercept),
        "market_test": _market_metrics(test, coefficient, intercept),
    }
    path = ctx.model_dir / "calibration.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def build_model(
    ctx: AppContext,
    force_download: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    download_sackmann(ctx, force=force_download)
    sackmann = load_matches(ctx)
    tennisdata_years = ctx.config.data.tennisdata_years
    if tennisdata_years:
        cutoff = pd.Timestamp(f"{min(tennisdata_years)}-01-01")
        sackmann = sackmann[sackmann["date"] < cutoff].copy()
        download_tennisdata(ctx, force=force_download)
        canonical = set(sackmann["winner_name"]) | set(sackmann["loser_name"])
        recent = load_tennisdata(ctx, canonical)
        if not recent.empty:
            matches = pd.concat([sackmann, recent], ignore_index=True)
        else:
            matches = sackmann
    else:
        matches = sackmann
    matches = matches.sort_values(
        ["date", "tourney_id", "match_num"], kind="stable"
    ).reset_index(drop=True)
    matches["match_key"] = matches.index
    latest = pd.to_datetime(matches["date"]).max()
    if pd.notna(latest):
        age_days = (pd.Timestamp.now(tz="UTC").tz_localize(None) - latest).days
        if age_days > 30:
            print(
                f"WARNING: latest result is {age_days} days old "
                f"({latest.date()}); live ratings may be stale"
            )
    for column in ("odds_w", "odds_l"):
        if column not in matches.columns:
            matches[column] = np.nan
    training, state = build_training_rows(matches, ctx.config.model.k_factor)
    save_training(training, ctx)
    save_state(state, ctx.model_dir / "elo_state.json")
    calibration_path = ctx.model_dir / "calibration.json"
    if freeze_calibration and calibration_path.exists():
        calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
        print("calibration frozen; Elo state refreshed")
    else:
        calibration = train_calibration(training, ctx)
    market = calibration.get("market_test") or {}
    print(
        f"matches={len(matches)} players={len(state.overall)} "
        f"coef={calibration['coefficient']:.6f} "
        f"test_brier={calibration['test']['brier']:.4f} "
        f"test_accuracy={calibration['test']['accuracy']:.3f} "
        f"market_n={market.get('n', 0)} "
        f"model_market_brier={market.get('model_brier')} "
        f"market_brier={market.get('market_brier')}"
    )
    return calibration


def backtest(ctx: AppContext) -> dict[str, Any]:
    training_path = ctx.processed_dir / "training.csv"
    calibration_path = ctx.model_dir / "calibration.json"
    if not training_path.exists() or not calibration_path.exists():
        build_model(ctx)
    training = pd.read_csv(training_path)
    calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
    frame = training.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    test_start = pd.Timestamp(ctx.config.model.calibration_test_start)
    test_end = pd.Timestamp(ctx.config.model.calibration_test_end)
    test = frame[(frame["date"] >= test_start) & (frame["date"] <= test_end)]
    result = _evaluate(
        test,
        float(calibration["coefficient"]),
        float(calibration["intercept"]),
    )
    payload = {
        "version": ctx.config.model.version,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "test": result,
        "market_test": _market_metrics(
            test,
            float(calibration["coefficient"]),
            float(calibration["intercept"]),
        ),
    }
    path = ctx.model_dir / "backtest.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return payload


@dataclass(frozen=True)
class ModelPrediction:
    player_a: str
    player_b: str
    probability_a: float
    probability_b: float
    elo_a: float
    elo_b: float
    matches_a: int
    matches_b: int


class TennisModel:
    def __init__(
        self,
        state: EloState,
        coefficient: float,
        intercept: float,
        min_matches: int,
        fuzzy_threshold: int,
        version: str,
    ) -> None:
        self.state = state
        self.coefficient = coefficient
        self.intercept = intercept
        self.min_matches = min_matches
        self.fuzzy_threshold = fuzzy_threshold
        self.version = version
        self._names = {
            normalize_name(name): name for name in state.overall
        }

    @classmethod
    def load(cls, ctx: AppContext) -> "TennisModel":
        state = load_state(ctx.model_dir / "elo_state.json")
        calibration = json.loads(
            (ctx.model_dir / "calibration.json").read_text(encoding="utf-8")
        )
        return cls(
            state=state,
            coefficient=float(calibration["coefficient"]),
            intercept=float(calibration["intercept"]),
            min_matches=ctx.config.model.min_matches,
            fuzzy_threshold=ctx.config.model.fuzzy_name_threshold,
            version=ctx.config.model.version,
        )

    def resolve(self, name: str) -> str | None:
        normalized = normalize_name(name)
        if not normalized:
            return None
        if normalized in self._names:
            return self._names[normalized]
        match = fuzz_process.extractOne(
            normalized,
            self._names.keys(),
            score_cutoff=self.fuzzy_threshold,
        )
        if match is None:
            return None
        return self._names[match[0]]

    def predict(self, player_a: str, player_b: str) -> ModelPrediction | None:
        resolved_a = self.resolve(player_a)
        resolved_b = self.resolve(player_b)
        if not resolved_a or not resolved_b or resolved_a == resolved_b:
            return None
        if (
            self.state.match_count(resolved_a) < self.min_matches
            or self.state.match_count(resolved_b) < self.min_matches
        ):
            return None
        elo_a = self.state.rating(resolved_a)
        elo_b = self.state.rating(resolved_b)
        probability_a = sigmoid(
            self.coefficient * (elo_a - elo_b) + self.intercept
        )
        return ModelPrediction(
            player_a=resolved_a,
            player_b=resolved_b,
            probability_a=probability_a,
            probability_b=1.0 - probability_a,
            elo_a=elo_a,
            elo_b=elo_b,
            matches_a=self.state.match_count(resolved_a),
            matches_b=self.state.match_count(resolved_b),
        )
