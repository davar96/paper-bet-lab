"""StatsBomb open-data ingestion for lineup-aware research.

StatsBomb publishes free event, lineup and match files on GitHub. Lineups are
small (about 20 KB), so the whole of La Liga is affordable to cache locally,
and they carry the piece the market prices late: who was actually on the pitch
and for how long.

Only matches and lineups are fetched. Event files are multi-megabyte each and
are not needed for a minutes-weighted player model.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from .config import AppContext

BASE_URL = "https://raw.githubusercontent.com/statsbomb/open-data/master/data"
COMPETITION_ID = 11  # La Liga

# StatsBomb season ids for the seasons football-data also prices.
SEASONS = {
    "2015/16": 27,
    "2016/17": 2,
    "2017/18": 1,
    "2018/19": 4,
    "2019/20": 42,
    "2020/21": 90,
}

LINEUP_COLUMNS = [
    "match_id",
    "season",
    "team",
    "player_id",
    "player_name",
    "minutes",
    "started",
]


def _cache_dir(ctx: AppContext) -> Path:
    path = ctx.raw_dir / "statsbomb"
    (path / "matches").mkdir(parents=True, exist_ok=True)
    (path / "lineups").mkdir(parents=True, exist_ok=True)
    return path


def _get(client: httpx.Client, url: str, attempts: int = 3) -> dict[str, Any] | None:
    for _ in range(attempts):
        try:
            response = client.get(url)
            if response.status_code == 200:
                return response.json()
            if response.status_code == 404:
                return None
        except Exception:  # noqa: BLE001 - transient network
            continue
    return None


def download_season(
    ctx: AppContext,
    season: str,
    *,
    workers: int = 6,
    force: bool = False,
) -> int:
    """Fetch one season's match list and every lineup, returning match count."""
    if season not in SEASONS:
        raise ValueError(f"unknown season {season!r}; expected one of {list(SEASONS)}")
    cache = _cache_dir(ctx)
    season_id = SEASONS[season]
    matches_path = cache / "matches" / f"{season_id}.json"
    with httpx.Client(
        timeout=30.0,
        follow_redirects=True,
        headers={"User-Agent": "paper-bet-lab/0.1"},
    ) as client:
        if force or not matches_path.exists():
            payload = _get(client, f"{BASE_URL}/matches/{COMPETITION_ID}/{season_id}.json")
            if payload is None:
                raise RuntimeError(f"could not fetch matches for {season}")
            matches_path.write_text(json.dumps(payload), encoding="utf-8")
        matches = json.loads(matches_path.read_text(encoding="utf-8"))
        wanted = [
            (int(match["match_id"]), cache / "lineups" / f"{match['match_id']}.json")
            for match in matches
            if force or not (cache / "lineups" / f"{match['match_id']}.json").exists()
        ]
        if wanted:

            def fetch(item: tuple[int, Path]) -> bool:
                match_id, path = item
                payload = _get(client, f"{BASE_URL}/lineups/{match_id}.json")
                if payload is None:
                    return False
                path.write_text(json.dumps(payload), encoding="utf-8")
                return True

            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(fetch, item) for item in wanted]
                for future in as_completed(futures):
                    future.result()
    return len(matches)


def download(ctx: AppContext, seasons: list[str] | None = None, **kwargs: Any) -> dict[str, int]:
    result: dict[str, int] = {}
    for season in seasons or list(SEASONS):
        result[season] = download_season(ctx, season, **kwargs)
    return result


def _minutes(player: dict[str, Any]) -> float:
    total = 0.0
    for interval in player.get("positions") or []:
        start = interval.get("from")
        end = interval.get("to")
        try:
            start_min = _clock(start) if start else 0.0
        except ValueError:
            continue
        end_min = _clock(end) if end else 90.0
        if end_min > start_min:
            total += end_min - start_min
    return min(total, 90.0)


def _clock(value: str) -> float:
    parts = str(value).split(":")
    if len(parts) != 2:
        raise ValueError(value)
    return float(parts[0]) + float(parts[1]) / 60.0


def load_matches(ctx: AppContext, seasons: list[str] | None = None) -> pd.DataFrame:
    cache = _cache_dir(ctx)
    rows: list[dict[str, Any]] = []
    for season in seasons or list(SEASONS):
        path = cache / "matches" / f"{SEASONS[season]}.json"
        if not path.exists():
            continue
        for match in json.loads(path.read_text(encoding="utf-8")):
            rows.append(
                {
                    "match_id": int(match["match_id"]),
                    "season": season,
                    "date": pd.Timestamp(match["match_date"]),
                    "home_team": match["home_team"]["home_team_name"],
                    "away_team": match["away_team"]["away_team_name"],
                    "home_goals": match.get("home_score"),
                    "away_goals": match.get("away_score"),
                }
            )
    if not rows:
        return pd.DataFrame(
            columns=["match_id", "season", "date", "home_team", "away_team", "home_goals", "away_goals"]
        )
    return pd.DataFrame(rows).sort_values(["date", "match_id"]).reset_index(drop=True)


def load_lineups(ctx: AppContext, seasons: list[str] | None = None) -> pd.DataFrame:
    cache = _cache_dir(ctx)
    matches = load_matches(ctx, seasons)
    if matches.empty:
        return pd.DataFrame(columns=LINEUP_COLUMNS)
    season_of = dict(zip(matches["match_id"], matches["season"]))
    rows: list[dict[str, Any]] = []
    for match_id in matches["match_id"]:
        path = cache / "lineups" / f"{match_id}.json"
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for team in payload:
            team_name = team.get("team_name")
            for player in team.get("lineup") or []:
                minutes = _minutes(player)
                if minutes <= 0:
                    continue
                rows.append(
                    {
                        "match_id": int(match_id),
                        "season": season_of.get(match_id),
                        "team": team_name,
                        "player_id": int(player["player_id"]),
                        "player_name": player.get("player_name"),
                        "minutes": minutes,
                        "started": bool(
                            (player.get("positions") or [{}])[0].get("from") == "00:00"
                        ),
                    }
                )
    if not rows:
        return pd.DataFrame(columns=LINEUP_COLUMNS)
    return pd.DataFrame(rows, columns=LINEUP_COLUMNS)
