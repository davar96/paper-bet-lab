from __future__ import annotations

import json
import os

import pandas as pd
import pytest

from paperlab.config import load_dotenv
from paperlab.fotmob import extract_match, load_dataset


def _payload() -> dict:
    return {
        "general": {
            "matchId": "1",
            "matchTimeUTCDate": "2024-01-01T00:00:00.000Z",
        },
        "header": {
            "teams": [{"name": "Home", "score": 2}, {"name": "Away", "score": 1}],
            "status": {"utcTime": "2024-01-01T00:00:00.000Z"},
        },
        "content": {
            "lineup": {
                "homeTeam": {
                    "starters": [{"id": 1, "name": "H1"}, {"id": 2, "name": "H2"}],
                    "subs": [{"id": 3, "name": "H3"}, {"id": 4, "name": "H4"}],
                    "unavailable": [{"id": 5, "name": "H5"}],
                },
                "awayTeam": {
                    "starters": [{"id": 11, "name": "A1"}],
                    "subs": [],
                    "unavailable": [],
                },
            },
            "matchFacts": {
                "events": {
                    "events": [
                        {
                            "type": "Substitution",
                            "time": 60,
                            "isHome": True,
                            "swap": [{"id": "1"}, {"id": "3"}],
                        }
                    ]
                }
            },
        },
    }


def test_extract_match_derives_minutes_and_roles() -> None:
    compact = extract_match(_payload(), "epl", "2023/2024")
    assert compact is not None
    assert compact["match_id"] == "1"
    assert compact["home_goals"] == 2 and compact["away_goals"] == 1
    minutes = {(p["player_id"], p["role"]): p["minutes"] for p in compact["players"]}
    assert minutes[(1, "starter")] == 60.0
    assert minutes[(3, "sub")] == 30.0
    assert minutes[(2, "starter")] == 90.0
    assert minutes[(4, "sub")] == 0.0
    assert minutes[(5, "unavailable")] == 0.0
    assert minutes[(11, "starter")] == 90.0
    teams = {p["player_id"]: p["team"] for p in compact["players"]}
    assert teams[1] == "Home" and teams[11] == "Away"


def test_extract_match_rejects_payloads_without_lineups() -> None:
    payload = _payload()
    payload["content"] = {}
    assert extract_match(payload, "epl", "2023/2024") is None


def test_load_dataset_reads_compact_files(ctx) -> None:
    directory = ctx.raw_dir / "fotmob" / "matches"
    directory.mkdir(parents=True)
    payload = {
        "match_id": "1",
        "league": "epl",
        "season": "2023/2024",
        "date": "2024-01-01T00:00:00.000Z",
        "home_team": "Home",
        "away_team": "Away",
        "home_goals": 2,
        "away_goals": 1,
        "players": [
            {
                "team": "Home",
                "player_id": 1,
                "player_name": "H1",
                "role": "starter",
                "minutes": 90.0,
                "market_value": None,
            },
            {
                "team": "Home",
                "player_id": 3,
                "player_name": "H-sub",
                "role": "sub",
                "minutes": 0.0,
                "market_value": None,
            },
            {
                "team": "Away",
                "player_id": 2,
                "player_name": "A1",
                "role": "starter",
                "minutes": 90.0,
                "market_value": None,
            },
        ],
    }
    (directory / "1.json").write_text(json.dumps(payload), encoding="utf-8")
    matches, lineups = load_dataset(ctx)
    assert len(matches) == 1
    # Unavailable and unused substitutes are kept with zero minutes so the
    # expected-lineup calculation can see who was absent.
    assert set(lineups["player_id"]) == {1, 2, 3}
    assert lineups.set_index("player_id")["minutes"].to_dict() == {
        1: 90.0,
        3: 0.0,
        2: 90.0,
    }


def test_load_dotenv_sets_missing_and_keeps_existing(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("THE_ODDS_API_KEY", raising=False)
    monkeypatch.setenv("OTHER_KEY", "keep")
    (tmp_path / ".env").write_text(
        "THE_ODDS_API_KEY=secret\nOTHER_KEY=overwrite\n# comment\n\n", encoding="utf-8"
    )
    load_dotenv(tmp_path)
    assert os.environ["THE_ODDS_API_KEY"] == "secret"
    assert os.environ["OTHER_KEY"] == "keep"
