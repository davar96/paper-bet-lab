from __future__ import annotations

import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss

from .config import AppContext
from .elo import EloState, sigmoid
from .resolver import NameResolver

VERSION = "ufc-elo-v1.0"
K_FACTOR = 32.0
_BOUT_RE = re.compile(r"\s+vs\.?\s+", re.IGNORECASE)


def _fresh(path: Path, max_age_hours: float) -> bool:
    if not path.exists() or path.stat().st_size <= 0:
        return False
    age = datetime.now().timestamp() - path.stat().st_mtime
    return age <= max_age_hours * 3600


def download_ufc(
    ctx: AppContext,
    force: bool = False,
    max_age_hours: float = 12.0,
) -> list[Path]:
    target = ctx.raw_dir / "ufc"
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for name, url in (
        ("fight_results.csv", ctx.config.data.ufc_results_url),
        ("event_details.csv", ctx.config.data.ufc_events_url),
    ):
        path = target / name
        if not force and _fresh(path, max_age_hours):
            paths.append(path)
            continue
        response = httpx.get(url, timeout=60, follow_redirects=True)
        response.raise_for_status()
        path.write_bytes(response.content)
        paths.append(path)
        print(f"ufc {name}: bytes={len(response.content)}")
    return paths


def load_ufc_fights(ctx: AppContext) -> pd.DataFrame:
    target = ctx.raw_dir / "ufc"
    results_path = target / "fight_results.csv"
    events_path = target / "event_details.csv"
    if not results_path.exists() or not events_path.exists():
        raise RuntimeError("No UFC data found. Run build-models --sport ufc first.")
    results = pd.read_csv(results_path)
    events = pd.read_csv(events_path)
    results["EVENT"] = results["EVENT"].astype(str).str.strip()
    events["EVENT"] = events["EVENT"].astype(str).str.strip()
    events["date"] = pd.to_datetime(events["DATE"], errors="coerce")
    events = events.dropna(subset=["date"])[["EVENT", "date"]].drop_duplicates("EVENT")
    frame = results.merge(events, on="EVENT", how="left")
    frame = frame.dropna(subset=["date", "BOUT", "OUTCOME"])
    frame["OUTCOME"] = frame["OUTCOME"].astype(str).str.strip()
    frame = frame[frame["OUTCOME"].isin(["W/L", "L/W"])].copy()
    parsed: list[dict[str, Any]] = []
    for row in frame.itertuples(index=False):
        parts = _BOUT_RE.split(str(row.BOUT).strip())
        if len(parts) != 2:
            continue
        first, second = (part.strip() for part in parts)
        if not first or not second or first == second:
            continue
        parsed.append(
            {
                "date": row.date,
                "event": row.EVENT,
                "fighter_a": first,
                "fighter_b": second,
                "a_won": row.OUTCOME == "W/L",
            }
        )
    data = pd.DataFrame(parsed).sort_values(["date", "event"]).reset_index(drop=True)
    if data.empty:
        raise RuntimeError("UFC data produced no completed fights.")
    return data


def _metrics(diff: np.ndarray, target: np.ndarray, coefficient: float, intercept: float) -> dict[str, Any]:
    probability = np.array(
        [sigmoid(coefficient * value + intercept) for value in diff],
        dtype=float,
    )
    baseline = np.array([sigmoid(value / 400.0) for value in diff], dtype=float)
    return {
        "n": int(len(diff)),
        "brier": float(brier_score_loss(target, probability)),
        "log_loss": float(log_loss(target, probability, labels=[0, 1])),
        "accuracy": float(accuracy_score(target, probability >= 0.5)),
        "baseline_brier": float(brier_score_loss(target, baseline)),
        "baseline_log_loss": float(log_loss(target, baseline, labels=[0, 1])),
        "baseline_accuracy": float(accuracy_score(target, baseline >= 0.5)),
    }


def build_ufc_model(
    ctx: AppContext,
    force: bool = False,
    freeze_calibration: bool = False,
) -> dict[str, Any]:
    download_ufc(ctx, force=force)
    fights = load_ufc_fights(ctx)
    state = EloState(k_factor=K_FACTOR, home_advantage=0.0)
    rows: list[dict[str, Any]] = []
    for row in fights.itertuples(index=False):
        diff = state.rating(row.fighter_a) - state.rating(row.fighter_b)
        rows.append(
            {
                "date": row.date,
                "elo_diff": diff,
                "target": 1 if row.a_won else 0,
            }
        )
        winner = row.fighter_a if row.a_won else row.fighter_b
        loser = row.fighter_b if row.a_won else row.fighter_a
        state.update(winner, loser)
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
    if train.empty or test.empty:
        raise RuntimeError("UFC calibration window produced no rows.")
    calibration = LogisticRegression(C=1.0, max_iter=2000)
    calibration.fit(
        train[["elo_diff"]].to_numpy(dtype=float),
        train["target"].to_numpy(dtype=int),
    )
    coefficient = float(calibration.coef_[0][0])
    intercept = float(calibration.intercept_[0])
    target_dir = ctx.sport_model_dir("ufc")
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "state.json").write_text(
        json.dumps(state.to_dict(), indent=2), encoding="utf-8"
    )
    payload = {
        "version": VERSION,
        "coefficient": coefficient,
        "intercept": intercept,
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
    calibration_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (target_dir / "backtest.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    print(
        f"ufc fights={len(fights)} fighters={len(state.ratings)} "
        f"coef={payload['coefficient']:.6f} "
        f"test_brier={payload['test']['brier']:.4f} "
        f"test_accuracy={payload['test']['accuracy']:.3f}"
    )
    return payload


class UFCModel:
    version = VERSION

    def __init__(self, state: EloState, coefficient: float, intercept: float) -> None:
        self.state = state
        self.coefficient = coefficient
        self.intercept = intercept
        self.resolver = NameResolver(
            set(state.ratings), threshold=88, team_aliases=False
        )

    @classmethod
    def load(cls, ctx: AppContext) -> "UFCModel | None":
        state_path = ctx.sport_model_dir("ufc") / "state.json"
        calibration_path = ctx.sport_model_dir("ufc") / "calibration.json"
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

    def predict(self, fighter_a: str, fighter_b: str) -> tuple[float, float] | None:
        resolved_a = self.resolve(fighter_a)
        resolved_b = self.resolve(fighter_b)
        if not resolved_a or not resolved_b or resolved_a == resolved_b:
            return None
        if self.state.match_count(resolved_a) < 3 or self.state.match_count(resolved_b) < 3:
            return None
        diff = self.state.rating(resolved_a) - self.state.rating(resolved_b)
        probability_a = sigmoid(self.coefficient * diff + self.intercept)
        return probability_a, 1.0 - probability_a
