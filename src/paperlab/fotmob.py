"""FotMob ingestion for lineup-aware research.

FotMob exposes a public JSON API used by its web app. Two endpoints are enough:

* ``/api/data/leagues?id={league}&season={season}`` lists every fixture with a
  match id, kick-off and score;
* ``/api/data/matchDetails?matchId={id}`` carries the lineup: starters, subs,
  coach, and an ``unavailable`` list (injuries and suspensions).

Only the compact lineup extract is cached — the raw payload is about 270 KB per
match, while the extract is a couple of KB — so a full research corpus stays
small and resumable.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from .config import AppContext

BASE_URL = "https://www.fotmob.com/api/data"
LEAGUES = {
    "epl": 47,
    "laliga": 87,
    "bundesliga": 54,
    "seriea": 55,
    "ligue1": 53,
}
DEFAULT_SEASONS = ["2019/2020", "2020/2021", "2021/2022", "2022/2023"]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
    ),
    "Accept": "application/json",
}

LINEUP_COLUMNS = [
    "match_id",
    "league",
    "season",
    "date",
    "home_team",
    "away_team",
    "team",
    "player_id",
    "player_name",
    "role",
    "minutes",
    "market_value",
]


def _cache(ctx: AppContext) -> Path:
    path = ctx.raw_dir / "fotmob"
    (path / "fixtures").mkdir(parents=True, exist_ok=True)
    (path / "matches").mkdir(parents=True, exist_ok=True)
    return path


def _get(client: httpx.Client, url: str, attempts: int = 3) -> dict[str, Any] | None:
    for attempt in range(attempts):
        try:
            response = client.get(url)
            if response.status_code == 200:
                return response.json()
            if response.status_code in {429, 403}:
                time.sleep(2.0 * (attempt + 1))
                continue
            if response.status_code == 404:
                return None
        except Exception:  # noqa: BLE001 - transient
            time.sleep(1.0 * (attempt + 1))
    return None


def fetch_fixtures(
    ctx: AppContext,
    league: str,
    season: str,
    client: httpx.Client | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    if league not in LEAGUES:
        raise ValueError(f"unknown league {league!r}; expected {list(LEAGUES)}")
    path = _cache(ctx) / "fixtures" / f"{league}_{season.replace('/', '-')}.json"
    if path.exists() and not force:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload.get("matches", [])
    own = client is None
    client = client or httpx.Client(headers=HEADERS, timeout=30.0, follow_redirects=True)
    try:
        payload = _get(
            client,
            f"{BASE_URL}/leagues?id={LEAGUES[league]}&season={season.replace('/', '%2F')}",
        )
    finally:
        if own:
            client.close()
    if payload is None:
        return []
    matches = payload.get("fixtures", {}).get("allMatches") or []
    path.write_text(json.dumps({"matches": matches}), encoding="utf-8")
    return matches


def _minutes_plan(payload: dict[str, Any]) -> dict[str, dict[int, float]]:
    """Side -> player id -> minutes off/on, derived from substitution events."""
    plan: dict[str, dict[int, float]] = {"home": {}, "away": {}}
    facts = payload.get("content", {}).get("matchFacts", {})
    events = (facts.get("events", {}) or {}).get("events") or []
    for event in events:
        if event.get("type") != "Substitution":
            continue
        swap = event.get("swap") or []
        if len(swap) != 2:
            continue
        ids: list[int] = []
        for player in swap:
            try:
                ids.append(int(player.get("id")))
            except (TypeError, ValueError):
                ids = []
                break
        if len(ids) != 2:
            continue
        side = "home" if event.get("isHome") else "away"
        minute = float(event.get("time") or 0.0)
        starters = {
            int(player["id"])
            for player in (
                payload["content"]["lineup"][side + "Team"].get("starters") or []
            )
            if player.get("id") is not None
        }
        out_id = ids[0] if ids[0] in starters else ids[1]
        in_id = ids[1] if out_id == ids[0] else ids[0]
        plan[side][out_id] = max(0.0, min(90.0, minute))
        plan[side][in_id] = max(0.0, 90.0 - minute)
    return plan


def extract_match(payload: dict[str, Any], league: str, season: str) -> dict[str, Any] | None:
    general = payload.get("general") or {}
    header = payload.get("header") or {}
    lineup = (payload.get("content") or {}).get("lineup") or {}
    teams = header.get("teams") or []
    if len(teams) != 2 or not lineup:
        return None
    match_id = str(general.get("matchId") or "")
    if not match_id:
        return None
    date = (header.get("status") or {}).get("utcTime") or general.get(
        "matchTimeUTCDate"
    )
    home_team, away_team = teams[0].get("name"), teams[1].get("name")
    plan = _minutes_plan(payload)
    rows: list[dict[str, Any]] = []
    for side, team in (("home", home_team), ("away", away_team)):
        block = lineup.get(side + "Team") or {}
        for player in block.get("starters") or []:
            pid = player.get("id")
            if pid is None:
                continue
            pid = int(pid)
            rows.append(
                {
                    "team": team,
                    "player_id": pid,
                    "player_name": player.get("name"),
                    "role": "starter",
                    "minutes": float(plan[side].get(pid, 90.0)),
                    "market_value": player.get("marketValue"),
                }
            )
        for player in block.get("subs") or []:
            pid = player.get("id")
            if pid is None:
                continue
            pid = int(pid)
            rows.append(
                {
                    "team": team,
                    "player_id": pid,
                    "player_name": player.get("name"),
                    "role": "sub",
                    "minutes": float(plan[side].get(pid, 0.0)),
                    "market_value": player.get("marketValue"),
                }
            )
        for player in block.get("unavailable") or []:
            pid = player.get("id")
            if pid is None:
                continue
            rows.append(
                {
                    "team": team,
                    "player_id": int(pid),
                    "player_name": player.get("name"),
                    "role": "unavailable",
                    "minutes": 0.0,
                    "market_value": player.get("marketValue"),
                }
            )
    compact = {
        "match_id": match_id,
        "league": league,
        "season": season,
        "date": date,
        "home_team": home_team,
        "away_team": away_team,
        "home_goals": teams[0].get("score"),
        "away_goals": teams[1].get("score"),
        "players": rows,
    }
    return compact


def download(
    ctx: AppContext,
    leagues: list[str] | None = None,
    seasons: list[str] | None = None,
    workers: int = 4,
    limit: int | None = None,
    verbose: bool = True,
) -> dict[str, int]:
    leagues = leagues or list(LEAGUES)
    seasons = seasons or DEFAULT_SEASONS
    cache = _cache(ctx)
    written = 0
    skipped = 0
    with httpx.Client(headers=HEADERS, timeout=30.0, follow_redirects=True) as client:
        for league in leagues:
            for season in seasons:
                fixtures = fetch_fixtures(ctx, league, season, client=client)
                if verbose:
                    print(f"fotmob {league} {season}: {len(fixtures)} fixtures")
                pending = []
                for match in fixtures:
                    match_id = str(match.get("id") or "")
                    if not match_id:
                        continue
                    path = cache / "matches" / f"{match_id}.json"
                    if path.exists():
                        skipped += 1
                        continue
                    pending.append((match_id, path))
                if limit is not None:
                    pending = pending[: max(0, limit - written)]
                if not pending:
                    continue

                def fetch(item: tuple[str, Path]) -> bool:
                    match_id, path = item
                    payload = _get(client, f"{BASE_URL}/matchDetails?matchId={match_id}")
                    if payload is None:
                        return False
                    compact = extract_match(payload, league, season)
                    if compact is None:
                        return False
                    path.write_text(json.dumps(compact), encoding="utf-8")
                    return True

                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [pool.submit(fetch, item) for item in pending]
                    for future in as_completed(futures):
                        if future.result():
                            written += 1
                if verbose:
                    print(f"  stored {written} total ({skipped} cached)")
                if limit is not None and written >= limit:
                    return {"written": written, "skipped": skipped}
    return {"written": written, "skipped": skipped}


def load_dataset(ctx: AppContext) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (matches, lineups) frames ready for the player model."""
    cache = _cache(ctx)
    match_rows: list[dict[str, Any]] = []
    lineup_rows: list[dict[str, Any]] = []
    for path in sorted((cache / "matches").glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        date = pd.Timestamp(payload["date"]) if payload.get("date") else pd.NaT
        if isinstance(date, pd.Timestamp) and date.tzinfo is not None:
            date = date.tz_convert("UTC").tz_localize(None)
        match_rows.append(
            {
                "match_id": payload["match_id"],
                "league": payload["league"],
                "season": payload["season"],
                "date": date,
                "home_team": payload["home_team"],
                "away_team": payload["away_team"],
                "home_goals": payload.get("home_goals"),
                "away_goals": payload.get("away_goals"),
            }
        )
        for player in payload.get("players") or []:
            lineup_rows.append(
                {
                    "match_id": payload["match_id"],
                    "league": payload["league"],
                    "season": payload["season"],
                    "team": player["team"],
                    "player_id": player["player_id"],
                    "player_name": player["player_name"],
                    "role": player["role"],
                    "minutes": player["minutes"],
                    "market_value": player.get("market_value"),
                }
            )
    matches = pd.DataFrame(match_rows)
    lineups = pd.DataFrame(lineup_rows)
    if not matches.empty:
        matches = matches.dropna(subset=["date", "home_goals", "away_goals"])
        matches["home_goals"] = pd.to_numeric(matches["home_goals"], errors="coerce")
        matches["away_goals"] = pd.to_numeric(matches["away_goals"], errors="coerce")
        matches = matches.dropna(subset=["home_goals", "away_goals"])
    if not lineups.empty:
        lineups["minutes"] = pd.to_numeric(lineups["minutes"], errors="coerce").fillna(0.0)
    return matches.reset_index(drop=True), lineups.reset_index(drop=True)
