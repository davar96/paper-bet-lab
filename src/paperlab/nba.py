from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss

from .config import AppContext
from .elo import EloState, expected_score, sigmoid
from .resolver import NameResolver

VERSION = "nba-elo-v1.0"
HOME_ADVANTAGE = 100.0
K_FACTOR = 20.0
SEASON_REGRESSION = 0.25
NBA_ALIASES = {
    "los angeles c": "LA Clippers",
    "los angeles clippers": "LA Clippers",
    "los angeles l": "Los Angeles Lakers",
    "la lakers": "Los Angeles Lakers",
}


def _season_range(ctx: AppContext) -> list[str]:
    start = int(ctx.config.data.nba_start_season.split("-")[0])
    end = int(ctx.config.data.nba_end_season.split("-")[0])
    return [f"{year}-{str(year + 1)[-2:]}" for year in range(start, end + 1)]


def _fresh(path: Path, max_age_hours: float) -> bool:
    if not path.exists() or path.stat().st_size <= 0:
        return False
    age = datetime.now().timestamp() - path.stat().st_mtime
    return age <= max_age_hours * 3600


def download_nba(
    ctx: AppContext,
    force: bool = False,
    max_age_hours: float = 12.0,
) -> list[Path]:
    from nba_api.stats.endpoints import leaguegamefinder

    target = ctx.raw_dir / "nba"
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    seasons = _season_range(ctx)
    for season in seasons:
        path = target / f"{season}.csv"
        current = season == seasons[-1]
        if not force and (
            _fresh(path, max_age_hours) if current else path.exists()
        ):
            if path.exists() and path.stat().st_size > 0:
                paths.append(path)
                continue
        try:
            frame = leaguegamefinder.LeagueGameFinder(
                season_nullable=season,
                league_id_nullable="00",
                season_type_nullable="Regular Season",
                timeout=60,
            ).get_data_frames()[0]
        except Exception as error:  # noqa: BLE001 - keep cached seasons usable
            print(f"skip NBA {season}: {error}")
            continue
        if frame.empty:
            print(f"skip NBA {season}: no games")
            continue
        frame.to_csv(path, index=False)
        paths.append(path)
        print(f"nba {season}: rows={len(frame)}")
    return paths


def load_nba_matches(ctx: AppContext) -> pd.DataFrame:
    frames = [
        pd.read_csv(path)
        for path in sorted((ctx.raw_dir / "nba").glob("*.csv"))
    ]
    if not frames:
        raise RuntimeError("No NBA data found. Run build-models --sport nba first.")
    raw = pd.concat(frames, ignore_index=True)
    raw["GAME_DATE"] = pd.to_datetime(raw["GAME_DATE"], errors="coerce")
    raw = raw.dropna(subset=["GAME_DATE", "MATCHUP", "PTS", "WL"])
    rows: list[dict[str, Any]] = []
    for game_id, group in raw.groupby("GAME_ID"):
        if len(group) != 2:
            continue
        home = group[group["MATCHUP"].str.contains(" vs. ", regex=False)]
        away = group[group["MATCHUP"].str.contains(" @ ", regex=False)]
        if len(home) != 1 or len(away) != 1:
            continue
        home_row = home.iloc[0]
        away_row = away.iloc[0]
        home_win = str(home_row["WL"]).upper() == "W"
        rows.append(
            {
                "date": home_row["GAME_DATE"],
                "game_id": str(game_id),
                "home_team": str(home_row["TEAM_NAME"]),
                "away_team": str(away_row["TEAM_NAME"]),
                "home_score": int(home_row["PTS"]),
                "away_score": int(away_row["PTS"]),
                "home_win": home_win,
                "margin": abs(int(home_row["PTS"]) - int(away_row["PTS"])),
                "season": str(home_row["SEASON_ID"]),
            }
        )
    frame = pd.DataFrame(rows).sort_values(["date", "game_id"]).reset_index(drop=True)
    if frame.empty:
        raise RuntimeError("NBA data produced no completed games.")
    return frame


def _metrics(diff: np.ndarray, target: np.ndarray, coefficient: float, intercept: float) -> dict[str, Any]:
    probability = np.array(
        [sigmoid(coefficient * value + intercept) for value in diff],
        dtype=float,
    )
    baseline = np.array([expected_score(value, 0.0) for value in diff], dtype=float)
    return {
        "n": int(len(diff)),
        "brier": float(brier_score_loss(target, probability)),
        "log_loss": float(log_loss(target, probability, labels=[0, 1])),
        "accuracy": float(accuracy_score(target, probability >= 0.5)),
        "baseline_brier": float(brier_score_loss(target, baseline)),
        "baseline_log_loss": float(log_loss(target, baseline, labels=[0, 1])),
        "baseline_accuracy": float(accuracy_score(target, baseline >= 0.5)),
    }


def build_nba_model(
    ctx: AppContext,
    force: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    download_nba(ctx, force=force)
    matches = load_nba_matches(ctx)
    state = EloState(k_factor=K_FACTOR, home_advantage=HOME_ADVANTAGE)
    rows: list[dict[str, Any]] = []
    current_season: str | None = None
    for row in matches.itertuples(index=False):
        season = str(row.date.year) if row.date.month >= 7 else str(row.date.year - 1)
        if current_season is not None and season != current_season:
            state.regress(SEASON_REGRESSION)
        current_season = season
        diff = (
            state.rating(row.home_team)
            + state.home_advantage
            - state.rating(row.away_team)
        )
        rows.append(
            {
                "date": row.date,
                "home_team": row.home_team,
                "away_team": row.away_team,
                "elo_diff": diff,
                "target": 1 if row.home_win else 0,
            }
        )
        winner = row.home_team if row.home_win else row.away_team
        loser = row.away_team if row.home_win else row.home_team
        state.update(
            winner,
            loser,
            home_winner=bool(row.home_win),
            margin=int(row.margin),
        )
    training = pd.DataFrame(rows)
    training["date"] = pd.to_datetime(training["date"])
    train_start = pd.Timestamp(ctx.config.model.calibration_train_start)
    train_end = pd.Timestamp(ctx.config.model.calibration_train_end)
    test_start = pd.Timestamp(ctx.config.model.calibration_test_start)
    test_end = pd.Timestamp(ctx.config.model.calibration_test_end)
    train = training[
        (training["date"] >= train_start) & (training["date"] <= train_end)
    ]
    test = training[
        (training["date"] >= test_start) & (training["date"] <= test_end)
    ]
    if train.empty or test.empty:
        raise RuntimeError("NBA calibration window produced no rows.")
    calibration = LogisticRegression(C=1.0, max_iter=2000)
    calibration.fit(
        train[["elo_diff"]].to_numpy(dtype=float),
        train["target"].to_numpy(dtype=int),
    )
    coefficient = float(calibration.coef_[0][0])
    intercept = float(calibration.intercept_[0])
    target_dir = ctx.sport_model_dir("nba")
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "state.json").write_text(
        json.dumps(state.to_dict(), indent=2), encoding="utf-8"
    )
    payload = {
        "version": VERSION,
        "coefficient": coefficient,
        "intercept": intercept,
        "home_advantage": HOME_ADVANTAGE,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train": _metrics(
            train["elo_diff"].to_numpy(dtype=float),
            train["target"].to_numpy(dtype=float),
            coefficient,
            intercept,
        ),
        "test": _metrics(
            test["elo_diff"].to_numpy(dtype=float),
            test["target"].to_numpy(dtype=float),
            coefficient,
            intercept,
        ),
    }
    calibration_path = target_dir / "calibration.json"
    if freeze_calibration and calibration_path.exists():
        existing = json.loads(calibration_path.read_text(encoding="utf-8"))
        existing["state_refreshed_at"] = payload["trained_at"]
        payload = existing
    (calibration_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (target_dir / "backtest.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    print(
        f"nba matches={len(matches)} teams={len(state.ratings)} "
        f"coef={payload['coefficient']:.6f} "
        f"test_brier={payload['test']['brier']:.4f} "
        f"test_accuracy={payload['test']['accuracy']:.3f}"
    )
    return payload


class NBAModel:
    version = VERSION

    def __init__(self, state: EloState, coefficient: float, intercept: float) -> None:
        self.state = state
        self.coefficient = coefficient
        self.intercept = intercept
        self.resolver = NameResolver(
            set(state.ratings), extra_aliases=NBA_ALIASES
        )

    @classmethod
    def load(cls, ctx: AppContext) -> "NBAModel | None":
        state_path = ctx.sport_model_dir("nba") / "state.json"
        calibration_path = ctx.sport_model_dir("nba") / "calibration.json"
        if not state_path.exists() or not calibration_path.exists():
            return None
        state = EloState.from_dict(
            json.loads(state_path.read_text(encoding="utf-8"))
        )
        calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
        return cls(
            state=state,
            coefficient=float(calibration["coefficient"]),
            intercept=float(calibration["intercept"]),
        )

    def resolve(self, name: str) -> str | None:
        return self.resolver.resolve(name)

    def predict(self, home: str, away: str) -> tuple[float, float] | None:
        resolved_home = self.resolve(home)
        resolved_away = self.resolve(away)
        if not resolved_home or not resolved_away:
            return None
        if resolved_home == resolved_away:
            return None
        if (
            self.state.match_count(resolved_home) < 5
            or self.state.match_count(resolved_away) < 5
        ):
            return None
        diff = (
            self.state.rating(resolved_home)
            + self.state.home_advantage
            - self.state.rating(resolved_away)
        )
        home_prob = sigmoid(self.coefficient * diff + self.intercept)
        return home_prob, 1.0 - home_prob
