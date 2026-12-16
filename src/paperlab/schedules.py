from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from rapidfuzz import fuzz

from .config import AppContext
from .kalshi import Event
from .names import normalize_name

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"

_MONTHS = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}

_EVENT_DATE_RE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})")

_TEAM_ALIASES = {
    "los angeles c": ["la clippers", "los angeles clippers", "lac"],
    "los angeles l": ["los angeles lakers", "lal"],
    "la clippers": ["los angeles clippers", "los angeles c", "lac"],
}


@dataclass(frozen=True)
class HomeAway:
    home: str
    away: str


def event_date(event: Event) -> datetime.date | None:
    match = _EVENT_DATE_RE.search(event.event_ticker)
    if match:
        year, month, day = match.groups()
        try:
            return datetime(
                2000 + int(year), _MONTHS[month], int(day), tzinfo=timezone.utc
            ).date()
        except (KeyError, ValueError):
            pass
    if event.start_time is not None:
        return event.start_time.astimezone(timezone.utc).date()
    return None


def _team_names(team: dict[str, Any]) -> list[str]:
    names = [
        team.get("displayName"),
        team.get("shortDisplayName"),
        team.get("name"),
        team.get("location"),
        team.get("abbreviation"),
    ]
    return [str(name).strip() for name in names if name]


def _score(left: str, right: str) -> float:
    a = normalize_name(left)
    b = normalize_name(right)
    if not a or not b:
        return 0.0
    left_variants = [a, *(_TEAM_ALIASES.get(a) or [])]
    right_variants = [b, *(_TEAM_ALIASES.get(b) or [])]
    best = 0.0
    for left_value in left_variants:
        for right_value in right_variants:
            if left_value == right_value:
                return 100.0
            best = max(
                best,
                fuzz.WRatio(left_value, right_value),
                fuzz.partial_ratio(left_value, right_value),
            )
    return best


def _match_team(label: str, candidates: list[list[str]]) -> int | None:
    best_index = None
    best_score = 0.0
    for index, names in enumerate(candidates):
        score = max((_score(label, name) for name in names), default=0.0)
        if score > best_score:
            best_score = score
            best_index = index
    if best_index is None or best_score < 82.0:
        return None
    return best_index


def _games(
    payload: dict[str, Any],
) -> list[tuple[list[str], list[str], datetime | None]]:
    games: list[tuple[list[str], list[str], datetime | None]] = []
    for event in payload.get("events") or []:
        competitions = event.get("competitions") or []
        if not competitions:
            continue
        competition = competitions[0]
        competitors = competition.get("competitors") or []
        home: list[str] = []
        away: list[str] = []
        for competitor in competitors:
            team = competitor.get("team") or {}
            names = _team_names(team)
            side = str(competitor.get("homeAway") or "").lower()
            if side == "home":
                home = names
            elif side == "away":
                away = names
        if home and away:
            start = _parse_espn_time(
                competition.get("date") or event.get("date")
            )
            games.append((home, away, start))
    return games


def _parse_espn_time(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _resolve_match(
    labels: list[str],
    games: list[tuple[list[str], list[str], datetime | None]],
) -> tuple[HomeAway, datetime | None] | None:
    for home_names, away_names, start in games:
        indices: list[int] = []
        for label in labels:
            index = _match_team(label, [home_names, away_names])
            if index is None or index in indices:
                indices = []
                break
            indices.append(index)
        if len(indices) != len(labels) or set(indices) != {0, 1}:
            continue
        by_side = {0: labels[indices.index(0)], 1: labels[indices.index(1)]}
        return HomeAway(home=by_side[0], away=by_side[1]), start
    return None


def enrich_home_away(
    events: list[Event],
    ctx: AppContext,
    timeout: float = 20.0,
) -> list[Event]:
    cache: dict[tuple[str, str], list[tuple[list[str], list[str], datetime | None]]] = {}
    enriched: list[Event] = []
    with httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": "paper-bet-lab/0.1"},
    ) as client:
        for event in events:
            sport = ctx.config.sports.get(event.sport)
            if (
                sport is None
                or event.home_team
                or event.away_team
                or not sport.espn
                or not event.league
            ):
                enriched.append(event)
                continue
            path = sport.espn.get(event.league)
            date = event_date(event)
            if not path or date is None:
                enriched.append(event)
                continue
            draw = event.draw_outcome
            labels = [name for name in event.outcomes if name != draw]
            if len(labels) != 2:
                enriched.append(event)
                continue
            key = (path, date.isoformat())
            if key not in cache:
                dates = [date + timedelta(days=offset) for offset in (-1, 0, 1)]
                found: list[tuple[list[str], list[str], datetime | None]] = []
                for lookup in dates:
                    url = f"{ESPN_BASE}/{path}/scoreboard"
                    try:
                        response = client.get(
                            url,
                            params={"dates": lookup.strftime("%Y%m%d")},
                        )
                        response.raise_for_status()
                        found.extend(_games(response.json()))
                    except Exception:  # noqa: BLE001 - best-effort schedule lookup
                        continue
                cache[key] = found
            resolved = _resolve_match(labels, cache[key])
            if resolved is None:
                enriched.append(event)
                continue
            home_away, espn_start = resolved
            changes: dict[str, Any] = {
                "home_team": home_away.home,
                "away_team": home_away.away,
                "title": f"{home_away.home} vs {home_away.away}",
            }
            if espn_start is not None:
                changes["start_time"] = espn_start
                changes["start_source"] = "espn"
            enriched.append(replace(event, **changes))
    return enriched
