from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

DEFAULT_RATING = 1500.0


def expected_score(rating_a: float, rating_b: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))


def sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def margin_multiplier(margin: int, cap: float = 1.6) -> float:
    return min(cap, 1.0 + math.log1p(max(0, abs(int(margin)))) / 6.0)


@dataclass
class EloState:
    k_factor: float = 20.0
    home_advantage: float = 0.0
    ratings: dict[str, float] = field(default_factory=dict)
    matches: dict[str, int] = field(default_factory=dict)

    def rating(self, name: str) -> float:
        return float(self.ratings.get(name, DEFAULT_RATING))

    def match_count(self, name: str) -> int:
        return int(self.matches.get(name, 0))

    def update(
        self,
        winner: str,
        loser: str,
        *,
        home_winner: bool | None = None,
        margin: int = 1,
    ) -> None:
        winner_rating = self.rating(winner)
        loser_rating = self.rating(loser)
        if home_winner is True:
            winner_rating += self.home_advantage
        elif home_winner is False:
            loser_rating += self.home_advantage
        expected = expected_score(winner_rating, loser_rating)
        delta = (
            self.k_factor
            * margin_multiplier(margin)
            * (1.0 - expected)
        )
        self.ratings[winner] = self.rating(winner) + delta
        self.ratings[loser] = self.rating(loser) - delta
        self.matches[winner] = self.match_count(winner) + 1
        self.matches[loser] = self.match_count(loser) + 1

    def update_draw(self, home: str, away: str) -> None:
        home_rating = self.rating(home) + self.home_advantage
        away_rating = self.rating(away)
        expected = expected_score(home_rating, away_rating)
        delta = self.k_factor * (0.5 - expected)
        self.ratings[home] = self.rating(home) + delta
        self.ratings[away] = self.rating(away) - delta
        self.matches[home] = self.match_count(home) + 1
        self.matches[away] = self.match_count(away) + 1

    def regress(self, fraction: float) -> None:
        if fraction <= 0:
            return
        for name, rating in self.ratings.items():
            self.ratings[name] = DEFAULT_RATING + (
                rating - DEFAULT_RATING
            ) * (1.0 - fraction)

    def to_dict(self) -> dict[str, Any]:
        return {
            "k_factor": self.k_factor,
            "home_advantage": self.home_advantage,
            "ratings": {key: float(value) for key, value in self.ratings.items()},
            "matches": {key: int(value) for key, value in self.matches.items()},
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "EloState":
        return cls(
            k_factor=float(payload.get("k_factor", 20.0)),
            home_advantage=float(payload.get("home_advantage", 0.0)),
            ratings={
                key: float(value)
                for key, value in (payload.get("ratings") or {}).items()
            },
            matches={
                key: int(value)
                for key, value in (payload.get("matches") or {}).items()
            },
        )
