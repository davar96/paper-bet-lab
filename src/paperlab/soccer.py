from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, log_loss

from .config import AppContext
from .elo import EloState
from .resolver import NameResolver

VERSION = "soccer-elo-v1.0"
HOME_ADVANTAGE = 65.0
K_FACTOR = 20.0
SEASON_REGRESSION = 0.20
DIVISIONS = {
    "epl": "E0",
    "laliga": "SP1",
    "bundesliga": "D1",
    "seriea": "I1",
    "ligue1": "F1",
    "eng_championship": "E1",
    "eng_league_one": "E2",
    "bundesliga2": "D2",
    "ligue2": "F2",
    "serie_b": "I2",
    "segunda": "SP2",
    "eredivisie": "N1",
    "portugal": "P1",
    "belgium": "B1",
    "turkey": "T1",
    "greece": "G1",
    "scotland_prem": "SC0",
}
SOCCER_ALIASES = {
    "man united": "Man United",
    "manchester united": "Man United",
    "man utd": "Man United",
    "man city": "Man City",
    "manchester city": "Man City",
    "newcastle": "Newcastle",
    "newcastle united": "Newcastle",
    "tottenham": "Tottenham",
    "spurs": "Tottenham",
    "west ham": "West Ham",
    "brighton": "Brighton",
    "nottm forest": "Nott'm Forest",
    "nottingham forest": "Nott'm Forest",
    "paris sg": "Paris SG",
    "psg": "Paris SG",
    "paris saint germain": "Paris SG",
}


def _season_codes(ctx: AppContext) -> list[str]:
    return [
        f"{year % 100:02d}{(year + 1) % 100:02d}"
        for year in range(
            ctx.config.data.soccer_start_year,
            ctx.config.data.soccer_end_year + 1,
        )
    ]


def _fresh(path: Path, max_age_hours: float) -> bool:
    if not path.exists() or path.stat().st_size <= 0:
        return False
    age = datetime.now().timestamp() - path.stat().st_mtime
    return age <= max_age_hours * 3600


def download_soccer(
    ctx: AppContext,
    force: bool = False,
    max_age_hours: float = 12.0,
) -> list[Path]:
    target = ctx.raw_dir / "football"
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        headers={"User-Agent": "paper-bet-lab/0.1"},
    ) as client:
        for league in ctx.config.data.soccer_leagues:
            division = DIVISIONS.get(league)
            if not division:
                print(f"skip soccer league {league}: no division mapping")
                continue
            codes = _season_codes(ctx)
            for code in codes:
                path = target / f"{league}_{code}.csv"
                current = code == codes[-1]
                if not force and (
                    _fresh(path, max_age_hours) if current else path.exists()
                ):
                    if path.exists() and path.stat().st_size > 0:
                        paths.append(path)
                        continue
                url = (
                    f"{ctx.config.data.football_data_base_url.rstrip('/')}/"
                    f"{code}/{division}.csv"
                )
                try:
                    response = client.get(url)
                except Exception as error:  # noqa: BLE001
                    print(f"skip soccer {league} {code}: {error}")
                    continue
                if response.status_code != 200 or len(response.content) < 500:
                    print(f"skip soccer {league} {code}: HTTP {response.status_code}")
                    continue
                path.write_bytes(response.content)
                paths.append(path)
                print(f"soccer {league} {code}: bytes={len(response.content)}")
    return paths


def load_soccer_matches(ctx: AppContext) -> dict[str, pd.DataFrame]:
    result: dict[str, pd.DataFrame] = {}
    for league in ctx.config.data.soccer_leagues:
        frames: list[pd.DataFrame] = []
        for path in sorted((ctx.raw_dir / "football").glob(f"{league}_*.csv")):
            try:
                frame = pd.read_csv(path, encoding="utf-8-sig")
            except Exception as error:  # noqa: BLE001
                print(f"skip soccer file {path.name}: {error}")
                continue
            if not {"HomeTeam", "AwayTeam", "FTHG", "FTAG"}.issubset(frame.columns):
                continue
            frame = frame.copy()
            frame["date"] = pd.to_datetime(
                frame.get("Date"), dayfirst=True, errors="coerce", format="mixed"
            )
            frame = frame.dropna(
                subset=["date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"]
            )
            frame["home_goals"] = pd.to_numeric(frame["FTHG"], errors="coerce")
            frame["away_goals"] = pd.to_numeric(frame["FTAG"], errors="coerce")
            frame = frame.dropna(subset=["home_goals", "away_goals"])
            frame["home_win"] = frame["home_goals"] > frame["away_goals"]
            frame["draw"] = frame["home_goals"] == frame["away_goals"]
            frame["league"] = league
            frames.append(
                frame[
                    [
                        "date",
                        "league",
                        "HomeTeam",
                        "AwayTeam",
                        "home_goals",
                        "away_goals",
                        "home_win",
                        "draw",
                    ]
                ]
            )
        if frames:
            result[league] = (
                pd.concat(frames, ignore_index=True)
                .sort_values(["date", "HomeTeam", "AwayTeam"])
                .reset_index(drop=True)
            )
    return result


def _multiclass_metrics(
    features: np.ndarray,
    targets: np.ndarray,
    model: LogisticRegression,
) -> dict[str, Any]:
    if len(targets) == 0:
        return {"n": 0}
    probabilities = model.predict_proba(features)
    classes = list(model.classes_)
    ordered = probabilities[:, [classes.index(index) for index in (0, 1, 2)]]
    one_hot = np.zeros_like(ordered)
    one_hot[np.arange(len(targets)), targets] = 1.0
    return {
        "n": int(len(targets)),
        "brier": float(np.mean(np.sum((ordered - one_hot) ** 2, axis=1))),
        "log_loss": float(log_loss(targets, ordered, labels=[0, 1, 2])),
        "accuracy": float(accuracy_score(targets, ordered.argmax(axis=1))),
        "draw_rate": float(np.mean(targets == 0)),
    }


def _build_league(
    frame: pd.DataFrame,
    league: str,
    ctx: AppContext,
    freeze_calibration: bool,
) -> dict[str, Any]:
    state = EloState(k_factor=K_FACTOR, home_advantage=HOME_ADVANTAGE)
    rows: list[dict[str, Any]] = []
    current_season: int | None = None
    for row in frame.itertuples(index=False):
        season = int(row.date.year) if row.date.month >= 7 else int(row.date.year - 1)
        if current_season is not None and season != current_season:
            state.regress(SEASON_REGRESSION)
        current_season = season
        diff = (
            state.rating(row.HomeTeam)
            + state.home_advantage
            - state.rating(row.AwayTeam)
        )
        if row.draw:
            target = 0
            state.update_draw(row.HomeTeam, row.AwayTeam)
        elif row.home_win:
            target = 1
            state.update(
                row.HomeTeam,
                row.AwayTeam,
                home_winner=True,
                margin=int(row.home_goals - row.away_goals),
            )
        else:
            target = 2
            state.update(
                row.AwayTeam,
                row.HomeTeam,
                home_winner=False,
                margin=int(row.away_goals - row.home_goals),
            )
        rows.append(
            {
                "date": row.date,
                "elo_diff": diff,
                "target": target,
            }
        )
    training = pd.DataFrame(rows)
    training["date"] = pd.to_datetime(training["date"])
    train = training[
        (training["date"] >= pd.Timestamp(ctx.config.model.calibration_train_start))
        & (training["date"] <= pd.Timestamp(ctx.config.model.calibration_train_end))
    ]
    test = training[
        (training["date"] >= pd.Timestamp(ctx.config.model.calibration_test_start))
        & (training["date"] <= pd.Timestamp(ctx.config.model.calibration_test_end))
    ]
    if train.empty or test.empty or train["target"].nunique() < 3:
        raise RuntimeError(f"{league}: calibration window produced incomplete rows")
    calibration = LogisticRegression(C=1.0, max_iter=3000)
    calibration.fit(
        train[["elo_diff"]].to_numpy(dtype=float),
        train["target"].to_numpy(dtype=int),
    )
    target_dir = ctx.sport_model_dir("soccer") / league
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "state.json").write_text(
        json.dumps(state.to_dict(), indent=2), encoding="utf-8"
    )
    payload = {
        "version": VERSION,
        "league": league,
        "home_advantage": HOME_ADVANTAGE,
        "classes": [int(value) for value in calibration.classes_],
        "coefficients": [float(value[0]) for value in calibration.coef_],
        "intercepts": [float(value) for value in calibration.intercept_],
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train": _multiclass_metrics(
            train[["elo_diff"]].to_numpy(dtype=float),
            train["target"].to_numpy(dtype=int),
            calibration,
        ),
        "test": _multiclass_metrics(
            test[["elo_diff"]].to_numpy(dtype=float),
            test["target"].to_numpy(dtype=int),
            calibration,
        ),
    }
    calibration_path = target_dir / "calibration.json"
    if freeze_calibration and calibration_path.exists():
        existing = json.loads(calibration_path.read_text(encoding="utf-8"))
        existing["state_refreshed_at"] = payload["trained_at"]
        payload = existing
    calibration_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (target_dir / "backtest.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    print(
        f"soccer {league} matches={len(frame)} teams={len(state.ratings)} "
        f"test_logloss={payload['test']['log_loss']:.4f} "
        f"test_accuracy={payload['test']['accuracy']:.3f}"
    )
    return payload


def build_soccer_model(
    ctx: AppContext,
    force: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    download_soccer(ctx, force=force)
    matches = load_soccer_matches(ctx)
    if not matches:
        raise RuntimeError("No soccer data found. Run build-models --sport soccer first.")
    payloads: dict[str, Any] = {}
    for league, frame in matches.items():
        try:
            payloads[league] = _build_league(
                frame, league, ctx, freeze_calibration
            )
        except Exception as error:  # noqa: BLE001 - one league should not stop others
            print(f"skip soccer model {league}: {error}")
    if not payloads:
        raise RuntimeError("No soccer league model could be built.")
    return payloads


class SoccerModel:
    version = VERSION

    def __init__(
        self,
        states: dict[str, EloState],
        calibrations: dict[str, dict[str, Any]],
    ) -> None:
        self.states = states
        self.calibrations = calibrations
        self.resolvers = {
            league: NameResolver(
                set(state.ratings), extra_aliases=SOCCER_ALIASES
            )
            for league, state in states.items()
        }

    @classmethod
    def load(cls, ctx: AppContext) -> "SoccerModel | None":
        states: dict[str, EloState] = {}
        calibrations: dict[str, dict[str, Any]] = {}
        base = ctx.sport_model_dir("soccer")
        if not base.exists():
            return None
        for directory in sorted(path for path in base.iterdir() if path.is_dir()):
            state_path = directory / "state.json"
            calibration_path = directory / "calibration.json"
            if not state_path.exists() or not calibration_path.exists():
                continue
            league = directory.name
            states[league] = EloState.from_dict(
                json.loads(state_path.read_text(encoding="utf-8"))
            )
            calibrations[league] = json.loads(
                calibration_path.read_text(encoding="utf-8")
            )
        if not states:
            return None
        return cls(states, calibrations)

    def resolve(self, league: str, name: str) -> str | None:
        resolver = self.resolvers.get(league)
        return resolver.resolve(name) if resolver else None

    def predict(
        self,
        league: str,
        home: str,
        away: str,
    ) -> dict[str, float] | None:
        state = self.states.get(league)
        calibration = self.calibrations.get(league)
        if state is None or calibration is None:
            return None
        resolved_home = self.resolve(league, home)
        resolved_away = self.resolve(league, away)
        if not resolved_home or not resolved_away or resolved_home == resolved_away:
            return None
        if (
            state.match_count(resolved_home) < 5
            or state.match_count(resolved_away) < 5
        ):
            return None
        diff = (
            state.rating(resolved_home)
            + state.home_advantage
            - state.rating(resolved_away)
        )
        classes = calibration.get("classes") or [0, 1, 2]
        coefficients = calibration["coefficients"]
        intercepts = calibration["intercepts"]
        logits = {
            int(class_index): float(coefficient) * diff + float(intercept)
            for class_index, coefficient, intercept in zip(
                classes, coefficients, intercepts
            )
        }
        maximum = max(logits.values())
        exp_values = {
            key: np.exp(value - maximum) for key, value in logits.items()
        }
        total = sum(exp_values.values())
        probabilities = {
            key: float(value / total) for key, value in exp_values.items()
        }
        return {
            "home": probabilities.get(1, 0.0),
            "draw": probabilities.get(0, 0.0),
            "away": probabilities.get(2, 0.0),
        }


_UCL_DATE_RE = re.compile(
    r"^\s*(?:[A-Z][a-z]{2}\s+)?([A-Z][a-z]{2})\s+(\d{1,2})(?:\s+(\d{4}))?\s*$"
)
_UCL_MATCH_RE = re.compile(
    r"^\s*(?:\d{1,2}:\d{2}\s+)?(.+?)\s+v\s+(.+?)\s+(\d+)-(\d+)\b"
)
_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}


def download_ucl(ctx: AppContext, force: bool = False) -> list[Path]:
    target = ctx.raw_dir / "ucl"
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        headers={"User-Agent": "paper-bet-lab/0.1"},
    ) as client:
        for year in range(
            ctx.config.data.ucl_start_year,
            ctx.config.data.ucl_end_year + 1,
        ):
            season = f"{year}-{str(year + 1)[-2:]}"
            path = target / f"{season}.txt"
            if not force and _fresh(path, 12.0):
                paths.append(path)
                continue
            url = f"{ctx.config.data.ucl_base_url.rstrip('/')}/{season}/cl.txt"
            try:
                response = client.get(url)
            except Exception as error:  # noqa: BLE001
                print(f"skip UCL {season}: {error}")
                continue
            if response.status_code != 200:
                print(f"skip UCL {season}: HTTP {response.status_code}")
                continue
            path.write_text(response.text, encoding="utf-8")
            paths.append(path)
            print(f"ucl {season}: bytes={len(response.content)}")
    return paths


def load_ucl_matches(ctx: AppContext) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for path in sorted((ctx.raw_dir / "ucl").glob("*.txt")):
        season_start = int(path.stem[:4])
        current_date: pd.Timestamp | None = None
        for line in path.read_text(encoding="utf-8").splitlines():
            date_match = _UCL_DATE_RE.match(line)
            if date_match:
                month_name, day, year = date_match.groups()
                month = _MONTHS.get(month_name)
                if month is None:
                    continue
                if year:
                    resolved_year = int(year)
                else:
                    resolved_year = season_start if month >= 7 else season_start + 1
                try:
                    current_date = pd.Timestamp(
                        year=resolved_year, month=month, day=int(day)
                    )
                except ValueError:
                    current_date = None
                continue
            if current_date is None:
                continue
            if "a.e.t" in line.lower() or "(pen." in line.lower():
                continue
            match = _UCL_MATCH_RE.match(line)
            if not match:
                continue
            home, away, home_goals, away_goals = match.groups()
            home = re.sub(r"\s*\([A-Z]{3}\)\s*$", "", home).strip()
            away = re.sub(r"\s*\([A-Z]{3}\)\s*$", "", away).strip()
            home_goals_int = int(home_goals)
            away_goals_int = int(away_goals)
            rows.append(
                {
                    "date": current_date,
                    "league": "ucl",
                    "HomeTeam": home,
                    "AwayTeam": away,
                    "home_goals": home_goals_int,
                    "away_goals": away_goals_int,
                    "home_win": home_goals_int > away_goals_int,
                    "draw": home_goals_int == away_goals_int,
                }
            )
    if not rows:
        return pd.DataFrame()
    return (
        pd.DataFrame(rows)
        .drop_duplicates(subset=["date", "HomeTeam", "AwayTeam"])
        .sort_values(["date", "HomeTeam", "AwayTeam"])
        .reset_index(drop=True)
    )


def build_ucl_model(
    ctx: AppContext,
    force: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    download_ucl(ctx, force=force)
    frame = load_ucl_matches(ctx)
    if frame.empty:
        raise RuntimeError("No UCL data found. Run build-models --sport soccer first.")
    return _build_league(frame, "ucl", ctx, freeze_calibration)
