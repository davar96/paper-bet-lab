from __future__ import annotations

import re
from pathlib import Path

import httpx
import pandas as pd

from .config import AppContext


SACKMANN_COLUMNS = [
    "tourney_id",
    "tourney_name",
    "surface",
    "tourney_date",
    "match_num",
    "winner_name",
    "loser_name",
    "score",
    "best_of",
    "round",
    "winner_rank",
    "loser_rank",
    "winner_rank_points",
    "loser_rank_points",
    "minutes",
    "w_ace",
    "w_df",
    "w_svpt",
    "w_1stIn",
    "w_1stWon",
    "w_2ndWon",
    "w_SvGms",
    "w_bpSaved",
    "w_bpFaced",
    "l_ace",
    "l_df",
    "l_svpt",
    "l_1stIn",
    "l_1stWon",
    "l_2ndWon",
    "l_SvGms",
    "l_bpSaved",
    "l_bpFaced",
    "winner_age",
    "loser_age",
    "winner_ht",
    "loser_ht",
    "winner_hand",
    "loser_hand",
]

_INVALID_SCORE = re.compile(r"W/O|RET|DEF|ABD|WALKOVER", re.IGNORECASE)


def _sackmann_url(ctx: AppContext, tour: str, year: int) -> str:
    return (
        f"{ctx.config.data.sackmann_base_url.rstrip('/')}/"
        f"{tour}/{tour}_matches_{year}.csv"
    )


def download_sackmann(ctx: AppContext, force: bool = False) -> list[Path]:
    target_dir = ctx.raw_dir / "sackmann"
    target_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    with httpx.Client(
        timeout=60.0,
        follow_redirects=True,
        headers={"User-Agent": "paper-bet-lab/0.1"},
    ) as client:
        for tour in ctx.config.tennis.tours:
            for year in range(
                ctx.config.data.sackmann_start_year,
                ctx.config.data.sackmann_end_year + 1,
            ):
                path = target_dir / f"{tour}_{year}.csv"
                if path.exists() and path.stat().st_size > 0 and not force:
                    downloaded.append(path)
                    continue
                url = _sackmann_url(ctx, tour, year)
                response = client.get(url)
                if response.status_code != 200:
                    print(f"skip {tour} {year}: HTTP {response.status_code}")
                    continue
                path.write_bytes(response.content)
                downloaded.append(path)
    return downloaded


def load_matches(ctx: AppContext) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for path in sorted((ctx.raw_dir / "sackmann").glob("*.csv")):
        tour = path.name.split("_", 1)[0]
        frame = pd.read_csv(path, usecols=lambda column: column in SACKMANN_COLUMNS)
        frame["tour"] = tour
        frames.append(frame)
    if not frames:
        raise RuntimeError("No Sackmann match files found. Run build-model first.")

    frame = pd.concat(frames, ignore_index=True)
    frame = frame.dropna(subset=["winner_name", "loser_name", "tourney_date"])
    frame["surface"] = frame["surface"].astype(str).str.strip()
    frame = frame[frame["surface"].isin(["Hard", "Clay", "Grass"])]
    frame = frame[~frame["score"].fillna("").str.contains(_INVALID_SCORE)]
    frame["date"] = pd.to_datetime(
        frame["tourney_date"].astype(int).astype(str),
        format="%Y%m%d",
        errors="coerce",
    )
    frame = frame.dropna(subset=["date"])
    frame = frame.sort_values(["date", "tourney_id", "match_num"], kind="stable")
    frame = frame.reset_index(drop=True)
    frame["match_key"] = frame.index
    return frame


def save_training(frame: pd.DataFrame, ctx: AppContext) -> Path:
    ctx.processed_dir.mkdir(parents=True, exist_ok=True)
    path = ctx.processed_dir / "training.csv"
    frame.to_csv(path, index=False)
    return path
